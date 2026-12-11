import json
from types import SimpleNamespace

import pytest
from catalog_test_support import WORKSPACE
from exchange_test_support import Tenant, replay

from spotultra.commands.develop import remediation, ship
from spotultra.commands.develop.evidence import command as evidence
from spotultra.commands.shared import connect, state, target
from spotultra.commands.shared.publish import bind_refresh, refreshing
from spotultra.commands.shared.session import opening
from spotultra.core.catalog.layout import MODEL_KIND
from spotultra.errors import ServiceError
from spotultra.exchange import layout

CONNECTION = "00000000-0000-4000-8000-0000000000c1"
DEPLOYED = "00000000-0000-4000-8000-0000000000d1"
SQL = {"type": "SQL", "path": "s.database.windows.net;d"}
NOT_REFRESHABLE = "NotRefreshable"
SOURCES_FAILED = "GetDatasources answered 500: the data sources could not be read"
EVIDENCE = ["read_model", "read_data_sources", "read_refresh_history", "read_refresh_schedule", "read_connections"]


class Modes(Tenant):
    def __init__(self, data):
        super().__init__(data)
        self.refreshable = True
        self.sources_error: str | None = None

    def _run(self, tool, step, arguments, folder, work, run_id):
        if tool == "refresh_model" and not self.refreshable:
            self.calls.append((tool, arguments))
            return {"tool": tool, "status": "completed", "files": [], "values": {"status": NOT_REFRESHABLE}}
        if tool == "read_data_sources" and self.sources_error is not None:
            self.calls.append((tool, arguments))
            self._file(folder, ("data-sources", "list.json"), run_id, error=self.sources_error)
            self._file(folder, ("data-sources", "connections.json"), run_id, self.item_connections)
            return {"tool": tool, "status": "completed", "files": [], "values": {}}
        return super()._run(tool, step, arguments, folder, work, run_id)


@pytest.fixture
def modes(catalog_root, project_dir):
    found = Modes(catalog_root.parent)
    found.query = lambda query: [{"v": 1}]
    found.data_sources = [{"datasourceType": "Sql", "connectionDetails": {"server": "s.database.windows.net", "database": "d"}, "datasourceId": "x"}]
    found.item_connections = [{"id": "x", "connectivityType": "PersonalCloud", "connectionDetails": SQL}]
    found.connections = [{"id": CONNECTION, "displayName": "c", "connectivityType": "ShareableCloud", "connectionDetails": SQL}]
    found.model = {"name": "Shop"}
    return found


def _ship(tenant, project_dir, **options):
    return replay(tenant, project_dir, lambda project, work: ship.run(project, work, log=lambda m: None, **options))


def _evidence(tenant, project_dir):
    return replay(tenant, project_dir, lambda project, work: evidence.run(project, work), command="evidence")


def _record(project_dir):
    return state.item(opening.open_project(project_dir), MODEL_KIND)


def _rounds(project_dir):
    found = {}
    for step in json.loads((opening.open_project(project_dir).work / "run" / "run.json").read_text())["steps"]:
        found.setdefault(step["round"], []).append(step["tool"])
    return list(found.values())


def _tools(tenant, *names):
    return [tool for tool, _ in tenant.calls if tool in names]


def _inspected(project_dir):
    return json.loads((opening.open_project(project_dir).evidence / "inspect.json").read_text())


def test_not_refreshable_answer_is_a_refresh_that_succeeded(project_dir, modes):
    modes.refreshable = False
    result = _ship(modes, project_dir)
    assert "stopped" not in result and result["model"]["refresh"] == {"status": NOT_REFRESHABLE}
    assert result["checks"]["failed"] == [] and _tools(modes, "run_queries") == ["run_queries"]
    recorded = _record(project_dir)
    assert recorded["refresh_status"] == NOT_REFRESHABLE and recorded["refreshed_at"]
    assert recorded["refresh_id"] is None and recorded["refresh_request_id"] is None


def test_unchanged_not_refreshable_model_is_skipped_without_reading_the_history(project_dir, modes):
    modes.refreshable = False
    _ship(modes, project_dir)
    modes.calls.clear()
    result = _ship(modes, project_dir)
    assert result["model"]["skipped"] and _tools(modes, "deploy_item", "refresh_model", "bind_connections") == []
    assert _rounds(project_dir) == [["read_data_sources", "read_connections"], ["run_queries"], EVIDENCE]


def test_unchanged_not_refreshable_model_still_rebinds_a_changed_connection(project_dir, modes):
    modes.refreshable = False
    _ship(modes, project_dir)
    modes.calls.clear()
    other = "00000000-0000-4000-8000-0000000000c2"
    modes.connections = [{"id": other, "displayName": "c2", "connectivityType": "ShareableCloud", "connectionDetails": SQL}]
    result = _ship(modes, project_dir)
    assert result["model"]["rebound"] and _tools(modes, "bind_connections", "refresh_model") == ["bind_connections", "refresh_model"]
    assert _tools(modes, "read_refresh_history") == ["read_refresh_history"] and _record(project_dir)["connection_ids"] == [other]


def test_a_deploy_clears_the_recorded_refresh_status(project_dir, modes):
    modes.refreshable = False
    _ship(modes, project_dir)
    modes.refreshable, modes.refresh_status = True, "Failed"
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("Amount: decimal", "Amount: {type: decimal, desc: Net amount.}"))
    result = _ship(modes, project_dir)
    assert result["stopped"] == "model refresh did not complete" and _record(project_dir)["refresh_status"] is None
    modes.calls.clear()
    modes.refresh_status = "Completed"
    result = _ship(modes, project_dir)
    assert _tools(modes, "read_refresh_history", "deploy_item", "refresh_model")[:3] == ["read_refresh_history", "deploy_item", "refresh_model"]
    assert "stopped" not in result and _record(project_dir)["refresh_status"] == "Completed"


def test_model_without_connections_gets_no_bind_request(project_dir, modes):
    modes.data_sources, modes.item_connections = [], []
    result = _ship(modes, project_dir)
    assert _tools(modes, "bind_connections") == [] and result["model"]["connections"] == []
    assert _rounds(project_dir)[:2] == [["deploy_item", "read_data_sources", "read_connections"], ["refresh_model"]]
    assert _record(project_dir)["connection_ids"] == []
    modes.calls.clear()
    result = _ship(modes, project_dir, rebind=True)
    assert result["model"]["skipped"] and _tools(modes, "bind_connections") == [] and _record(project_dir)["connection_ids"] == []


def test_bind_and_refresh_keeps_the_empty_bind_for_other_callers(project_dir, modes):
    modes.data_sources, modes.item_connections = [], []

    def bound(project, work):
        sources, connections = work.round(connect.reads(target.ModelTarget(WORKSPACE, DEPLOYED), WORKSPACE))
        return bind_refresh.bind_and_refresh(project, work, target.ModelTarget(WORKSPACE, DEPLOYED), connect.plan(sources, connections, project), True, False)

    assert replay(modes, project_dir, bound, command="connection")["connections"] == []
    assert modes.bindings == [] and _tools(modes, "bind_connections") == ["bind_connections"]


def test_evidence_records_a_filed_data_source_failure(project_dir, modes):
    state.record(opening.open_project(project_dir), MODEL_KIND, item_id=DEPLOYED, workspace_id=WORKSPACE, name="Shop")
    modes.sources_error = SOURCES_FAILED
    _evidence(modes, project_dir)
    assert _inspected(project_dir)["datasources"] == {"error": SOURCES_FAILED}
    binding = json.loads((opening.open_project(project_dir).evidence / "binding.json").read_text())
    assert [b["connection_id"] for b in binding] == [CONNECTION]


@pytest.mark.parametrize(("status", "failed"), [("NotRefreshable", False), ("Completed", False), ("Failed", True)])
def test_remediation_counts_only_a_refresh_that_did_not_succeed(status, failed):
    names = layout.names()
    shown, members = names["result"], names["members"]
    result = {shown["model"]: {shown["model"]: "Shop", shown["refresh"]: {members["refresh_status"]: status}}}
    codes = [f[names["remediation"]["kind"]] for f in remediation.build(result)[names["remediation"]["failures"]]]
    assert (names["remediation"]["codes"]["refresh"] in codes) is failed


def test_catalog_connections_are_those_the_catalog_records_for_the_projects_data_sources(catalog_root, monkeypatch):
    held = {"crm": ["c2", "c1"], "erp": ["c3"]}
    monkeypatch.setattr(connect.catalog_roots, "tenant", lambda: "t")
    monkeypatch.setattr(connect.catalog_mapping, "usable_connections", lambda root, ds, tenant: held[ds])
    both = SimpleNamespace(data_sources=["crm", "erp"], connection=None)
    assert connect.catalog_connections(both) == ("c1", "c2", "c3") and connect.named(both) is None
    assert connect.named(SimpleNamespace(data_sources=["erp"], connection=None)) == "c3"


def test_ship_binds_the_recorded_connection_when_a_personal_one_shares_its_path(project_dir, modes, monkeypatch):
    other = "00000000-0000-4000-8000-0000000000c8"
    personal = {"id": "00000000-0000-4000-8000-0000000000c9", "displayName": "p", "connectivityType": "PersonalCloud", "connectionDetails": SQL}
    modes.connections = [*modes.connections, personal]
    monkeypatch.setattr(connect, "catalog_connections", lambda project: (CONNECTION, other))
    _ship(modes, project_dir)
    assert _record(project_dir)["connection_ids"] == [CONNECTION]


@pytest.mark.parametrize("status", ["Completed", "NotRefreshable", "Failed"])
def test_discovery_completion_remains_stricter_than_refresh_success(status):
    result = {target.member("refresh_status"): status}
    assert refreshing.refresh_succeeded(status) is (status != "Failed")
    if status == "Completed":
        assert refreshing.completed(result) is result
    else:
        with pytest.raises(ServiceError, match=status):
            refreshing.completed(result)
