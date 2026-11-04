import pytest

from spotultra.cli import parser
from spotultra.commands import manage
from spotultra.core.project import load
from spotultra.errors import ProjectError


class Response:
    def __init__(self, body):
        self.body = body

    def ok(self, action):
        return self.body


def test_inspect_reads_service_binding_and_refresh_evidence(report_dir, monkeypatch):
    monkeypatch.setattr(manage, "_target", lambda p, m: ("workspace", "model"))
    monkeypatch.setattr(manage.fabric, "find", lambda *a: "report")
    monkeypatch.setattr(manage.fabric, "workspace_id", lambda w: "workspace")
    monkeypatch.setattr(manage.powerbi, "datasources", lambda *a: [{"datasourceType": "AzureDataLakeStorage"}])
    calls = []

    def call(method, path, body=None):
        calls.append((method, path, body))
        if path.endswith("/reports/report"):
            return Response({"id": "report", "datasetId": "model"})
        if "/refreshes?" in path:
            return Response({"value": [{"status": "Completed"}]})
        return Response({"enabled": True})

    monkeypatch.setattr(manage.powerbi, "_call", call)
    result = manage.inspect(load(report_dir))
    assert result["report_bound_to_intended_model"] is True
    assert result["refresh_history"] == [{"status": "Completed"}]
    assert all(method == "GET" for method, _, _ in calls)


def test_inspect_detects_wrong_service_binding(report_dir, monkeypatch):
    monkeypatch.setattr(manage, "_target", lambda p, m: ("workspace", "model"))
    monkeypatch.setattr(manage.fabric, "find", lambda *a: "report")
    monkeypatch.setattr(manage.fabric, "workspace_id", lambda w: "workspace")
    monkeypatch.setattr(manage.powerbi, "datasources", lambda *a: [])
    monkeypatch.setattr(manage.powerbi, "_call", lambda *a: Response({"datasetId": "other"}))
    assert manage.inspect(load(report_dir))["report_bound_to_intended_model"] is False


def test_schedule_writes_once_and_reads_back(project_dir, monkeypatch):
    monkeypatch.setattr(manage, "_target", lambda p, m: ("workspace", "model"))
    calls = []

    def call(method, path, body=None):
        calls.append((method, path, body))
        return Response({"enabled": True, "times": ["06:30"]})

    monkeypatch.setattr(manage.powerbi, "_call", call)
    result = manage.schedule(load(project_dir), None, "06:30", "Central Standard Time", ["Monday", "Tuesday"])
    assert [c[0] for c in calls] == ["PATCH", "GET"]
    assert calls[0][2] == {
        "value": {
            "enabled": True,
            "days": ["Monday", "Tuesday"],
            "times": ["06:30"],
            "localTimeZoneId": "Central Standard Time",
            "notifyOption": "NoNotification",
        }
    }
    assert result["refresh_schedule"]["enabled"] is True


@pytest.mark.parametrize("time", ["25:00", "06:15", "6:30", "06:30:00"])
def test_schedule_rejects_invalid_time_before_network(project_dir, monkeypatch, time):
    monkeypatch.setattr(manage, "_target", lambda *a: pytest.fail("must not resolve model"))
    with pytest.raises(ProjectError):
        manage.schedule(load(project_dir), None, time, "Central Standard Time", ["Monday"])


def test_cli_defaults_and_existing_query_parser():
    args = parser().parse_args(["schedule", "-p", "project", "--timezone", "GMT Standard Time"])
    assert args.time == "06:30" and args.timezone == "GMT Standard Time"
    assert args.days == ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    with pytest.raises(SystemExit):
        parser().parse_args(["schedule", "-p", "project"])
    assert parser().parse_args(["inspect", "--model", "Shop"]).model == "Shop"
    assert parser().parse_args(["query", 'ROW("v", 1)']).dax == 'ROW("v", 1)'


def test_remove_model_deletes_only_explicit_resolved_model(project_dir, monkeypatch):
    requested = []
    calls = []

    def target(project, model):
        requested.append(model)
        return "workspace", "probe"

    def call(method, path, body=None):
        calls.append((method, path, body))
        return Response({})

    monkeypatch.setattr(manage, "_target", target)
    monkeypatch.setattr(manage.powerbi, "_call", call)
    monkeypatch.setattr(manage.powerbi.fabric, "is_personal", lambda w: False)
    result = manage.remove_model(load(project_dir), "Diagnostic Probe")
    assert requested == ["Diagnostic Probe"]
    assert calls == [("DELETE", "/groups/workspace/datasets/probe", None)]
    assert result == {"workspace_id": "workspace", "model_id": "probe", "requested_model": "Diagnostic Probe", "deleted": True}


def test_remove_model_requires_explicit_model(project_dir, monkeypatch):
    with pytest.raises(SystemExit):
        parser().parse_args(["remove-model", "-p", "project"])
    assert parser().parse_args(["remove-model", "--model", "Probe"]).model == "Probe"
    monkeypatch.setattr(manage, "_target", lambda *a: pytest.fail("must not resolve model"))
    with pytest.raises(ProjectError):
        manage.remove_model(load(project_dir), " ")


def test_remove_model_forgets_the_deleted_item(project_dir, monkeypatch):
    from spotultra.commands import state

    monkeypatch.setattr(manage, "_target", lambda project, model: ("workspace", "probe"))
    monkeypatch.setattr(manage.powerbi, "_call", lambda method, path, body=None: Response({}))
    monkeypatch.setattr(manage.powerbi.fabric, "is_personal", lambda w: False)
    project = load(project_dir)
    state.record(project, "SemanticModel", "Probe", workspace_id="workspace", item_id="probe", deployed_at="2026-01-01T00:00:00Z")
    state.record(project, "SemanticModel", "Other", workspace_id="workspace", item_id="other", deployed_at="2026-01-01T00:00:00Z")
    result = manage.remove_model(project, "Probe")
    assert result["deleted"] is True and result["forgotten"] == 2
    assert state.item(project, "SemanticModel", "Probe") == {} and state.item(project, "SemanticModel", "Other")["item_id"] == "other"
