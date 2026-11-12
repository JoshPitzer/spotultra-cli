import pytest

from spotultra.cli import parser as cli_parser
from spotultra.commands.operate import inspect as inspect_cmd
from spotultra.commands.operate import remove_model as remove_model_cmd
from spotultra.commands.operate import schedule as schedule_cmd
from spotultra.commands.shared import publish
from spotultra.core.project import load
from spotultra.errors import ProjectError


class Response:
    def __init__(self, body):
        self.body = body

    def ok(self, action):
        return self.body


def test_inspect_reads_service_binding_and_refresh_evidence(report_dir, monkeypatch):
    monkeypatch.setattr(publish, "deployed", lambda p, m: ("workspace", "model"))
    monkeypatch.setattr(inspect_cmd.fabric, "find", lambda *a: "report")
    monkeypatch.setattr(inspect_cmd.fabric, "workspace_id", lambda w: "workspace")
    monkeypatch.setattr(inspect_cmd.powerbi, "datasources", lambda *a: [{"datasourceType": "AzureDataLakeStorage"}])
    calls = []

    def call(method, path, body=None):
        calls.append((method, path, body))
        if path.endswith("/reports/report"):
            return Response({"id": "report", "datasetId": "model"})
        if "/refreshes?" in path:
            return Response({"value": [{"status": "Completed"}]})
        return Response({"enabled": True})

    monkeypatch.setattr(inspect_cmd.powerbi, "_call", call)
    result = inspect_cmd.run(load(report_dir))
    assert result["report_bound_to_intended_model"] is True
    assert result["refresh_history"] == [{"status": "Completed"}]
    assert all(method == "GET" for method, _, _ in calls)


def test_inspect_detects_wrong_service_binding(report_dir, monkeypatch):
    monkeypatch.setattr(publish, "deployed", lambda p, m: ("workspace", "model"))
    monkeypatch.setattr(inspect_cmd.fabric, "find", lambda *a: "report")
    monkeypatch.setattr(inspect_cmd.fabric, "workspace_id", lambda w: "workspace")
    monkeypatch.setattr(inspect_cmd.powerbi, "datasources", lambda *a: [])
    monkeypatch.setattr(inspect_cmd.powerbi, "_call", lambda *a: Response({"datasetId": "other"}))
    assert inspect_cmd.run(load(report_dir))["report_bound_to_intended_model"] is False


def test_schedule_writes_once_and_reads_back(project_dir, monkeypatch):
    monkeypatch.setattr(publish, "deployed", lambda p, m: ("workspace", "model"))
    calls = []

    def call(method, path, body=None):
        calls.append((method, path, body))
        return Response({"enabled": True, "times": ["06:30"]})

    monkeypatch.setattr(inspect_cmd.powerbi, "_call", call)
    result = schedule_cmd.run(load(project_dir), None, "06:30", "Central Standard Time", ["Monday", "Tuesday"])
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
    monkeypatch.setattr(publish, "deployed", lambda *a: pytest.fail("must not resolve model"))
    with pytest.raises(ProjectError):
        schedule_cmd.run(load(project_dir), None, time, "Central Standard Time", ["Monday"])


def test_cli_defaults_and_existing_query_parser():
    args = cli_parser.build().parse_args(["schedule", "-p", "project", "--timezone", "GMT Standard Time"])
    assert args.time == "06:30" and args.timezone == "GMT Standard Time"
    assert args.days == ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    with pytest.raises(SystemExit):
        cli_parser.build().parse_args(["schedule", "-p", "project"])
    assert cli_parser.build().parse_args(["inspect", "--model", "Shop"]).model == "Shop"
    assert cli_parser.build().parse_args(["query", 'ROW("v", 1)']).dax == 'ROW("v", 1)'


def test_remove_model_deletes_only_explicit_resolved_model(project_dir, monkeypatch):
    requested = []
    calls = []

    def target(project, model):
        requested.append(model)
        return "workspace", "probe"

    def call(method, path, body=None):
        calls.append((method, path, body))
        return Response({})

    monkeypatch.setattr(publish, "deployed", target)
    monkeypatch.setattr(inspect_cmd.powerbi, "_call", call)
    monkeypatch.setattr(inspect_cmd.powerbi.fabric, "is_personal", lambda w: False)
    result = remove_model_cmd.run(load(project_dir), "Diagnostic Probe")
    assert requested == ["Diagnostic Probe"]
    assert calls == [("DELETE", "/groups/workspace/datasets/probe", None)]
    assert result == {"workspace_id": "workspace", "model_id": "probe", "requested_model": "Diagnostic Probe", "deleted": True}


def test_remove_model_requires_explicit_model(project_dir, monkeypatch):
    with pytest.raises(SystemExit):
        cli_parser.build().parse_args(["remove-model", "-p", "project"])
    assert cli_parser.build().parse_args(["remove-model", "--model", "Probe"]).model == "Probe"
    monkeypatch.setattr(publish, "deployed", lambda *a: pytest.fail("must not resolve model"))
    with pytest.raises(ProjectError):
        remove_model_cmd.run(load(project_dir), " ")


def test_remove_model_forgets_the_deleted_item(project_dir, monkeypatch):
    from spotultra.commands.shared import state

    monkeypatch.setattr(publish, "deployed", lambda project, model: ("workspace", "probe"))
    monkeypatch.setattr(inspect_cmd.powerbi, "_call", lambda method, path, body=None: Response({}))
    monkeypatch.setattr(inspect_cmd.powerbi.fabric, "is_personal", lambda w: False)
    project = load(project_dir)
    state.record(project, "SemanticModel", "Probe", workspace_id="workspace", item_id="probe", deployed_at="2026-01-01T00:00:00Z")
    state.record(project, "SemanticModel", "Other", workspace_id="workspace", item_id="other", deployed_at="2026-01-01T00:00:00Z")
    result = remove_model_cmd.run(project, "Probe")
    assert result["deleted"] is True and result["forgotten"] == 2
    assert state.item(project, "SemanticModel", "Probe") == {} and state.item(project, "SemanticModel", "Other")["item_id"] == "other"
