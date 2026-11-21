import json
from pathlib import Path

import pytest

from spotultra import config
from spotultra.commands.shared import publish, state
from spotultra.commands.sources import discover
from spotultra.core.discovery import models
from spotultra.core.project import load
from spotultra.errors import ProjectError, ServiceError


class Service:
    def __init__(self):
        self.items, self.calls, self.fail, self.listed = {}, [], set(), [{"Name": "T"}]
        self.refreshes = 0

    def workspace_id(self, workspace):
        return "ws"

    def find(self, workspace, item_type, name):
        return self.items.get((item_type, name))

    def deploy(self, workspace, item_type, name, parts, existing):
        self.calls.append("deploy")
        self.items[(item_type, name)] = existing or f"{name}-id"
        return {"type": item_type, "name": name, "id": self.items[(item_type, name)], "created": existing is None}

    def refresh(self, workspace, model):
        self.calls.append("refresh")
        self.refreshes += 1
        return {"status": "Completed", "seconds": 1, "id": 200 + self.refreshes, "requestId": f"req-{self.refreshes}"}

    def execute_dax(self, workspace, model, query):
        kind = next((k for k in ("presence", "sample", "joins", "stats") if k in self.fail and self._is(k, query)), None)
        if kind:
            raise ServiceError(f"{kind} query rejected")
        if query == f"EVALUATE '{models.TABLES}'":
            return self.listed
        if query == f"EVALUATE '{models.SCHEMA}'":
            return [{"Table": "T", "Name": "Id", "Position": 0, "TypeName": "Text.Type"}]
        if query == f"EVALUATE '{models.ROWS}'":
            return [{"Table": "T", "Rows": 2}]
        return []

    @staticmethod
    def _is(kind, query):
        return {"presence": '"present"' in query, "sample": '"sample"' in query, "stats": '"nonblank"' in query, "joins": "UNION" in query or "ROW(" in query}[
            kind
        ]


@pytest.fixture
def fake(project_dir, monkeypatch):
    service = Service()
    for module in (discover, publish):
        monkeypatch.setattr(module, "fabric", service)
        monkeypatch.setattr(module, "powerbi", service)
    monkeypatch.setattr(discover.connect, "bind", lambda *a: [])
    (project_dir / "spotultra.yaml").write_text("name: Shop\nworkspace: W\nsource: {template: adls-csv, params: {SourceUrl: u}}\n")
    return service


def _discover(project_dir, **kw):
    return discover.run(load(project_dir), log=lambda s: None, **kw)


def test_discover_prints_the_model_guide_after_the_draft(project_dir, fake):
    lines = []
    discover.run(load(project_dir), log=lines.append)
    assert lines[-1].startswith("## model.yaml") and "## checks.yaml" not in lines[-1] and "source template: adls-csv" in lines[-1]
    assert lines[-2].startswith("model draft: ")


def test_first_run_records_the_refresh_and_profile(project_dir, fake):
    result = _discover(project_dir)
    known = state.item(load(project_dir), "SemanticModel", "Shop Discovery")
    assert fake.calls == ["deploy", "refresh"] and "resumed" not in result
    assert (known["refresh_id"], known["refresh_request_id"], known["profiled_refresh_id"]) == (201, "req-1", 201)


def test_rerun_after_success_refreshes_again(project_dir, fake):
    _discover(project_dir)
    fake.calls.clear()
    _discover(project_dir)
    assert fake.calls == ["deploy", "refresh"]


def test_failed_query_after_refresh_resumes_without_deploy_or_refresh(project_dir, fake):
    fake.fail.add("stats")
    with pytest.raises(ServiceError):
        _discover(project_dir)
    assert not (project_dir / "profile.md").exists()
    fake.fail.clear()
    fake.calls.clear()
    result = _discover(project_dir)
    assert fake.calls == [] and result["resumed"] == "resumed from refresh 201"
    assert (project_dir / "profile.md").exists()
    fake.calls.clear()
    _discover(project_dir)
    assert fake.calls == ["deploy", "refresh"]


def test_changed_definition_does_not_resume(project_dir, fake):
    fake.fail.add("stats")
    with pytest.raises(ServiceError):
        _discover(project_dir)
    fake.fail.clear()
    fake.calls.clear()
    (project_dir / "spotultra.yaml").write_text("name: Shop\nworkspace: W\nsource: {template: adls-csv, params: {SourceUrl: u}, sample_rows: 10}\n")
    _discover(project_dir)
    assert fake.calls == ["deploy", "refresh"]


def test_missing_item_does_not_resume(project_dir, fake):
    fake.fail.add("stats")
    with pytest.raises(ServiceError):
        _discover(project_dir)
    fake.fail.clear()
    fake.items.clear()
    fake.calls.clear()
    _discover(project_dir)
    assert fake.calls == ["deploy", "refresh"]


@pytest.mark.parametrize(
    ("failing", "note"), [("sample", "type hints unavailable: sample query rejected"), ("presence", "type hints unavailable: presence query rejected")]
)
def test_hint_queries_are_best_effort(project_dir, fake, failing, note):
    fake.fail.add(failing)
    result = _discover(project_dir)
    assert result["notes"] == [note]
    assert note in (project_dir / "profile.md").read_text()
    assert json.loads((project_dir / ".spotultra" / "discovery" / "profile.json").read_text())["notes"] == [note]


def test_join_queries_are_best_effort(project_dir, fake, monkeypatch):
    monkeypatch.setattr(discover.joins, "candidates", lambda profiles: [("x",)])
    monkeypatch.setattr(discover.joins, "queries", lambda pairs: ['EVALUATE ROW("i", 1)'])
    fake.fail.add("joins")
    result = _discover(project_dir)
    assert result["notes"] == ["joins unavailable: joins query rejected"] and result["joins"] == 0
    assert (project_dir / "profile.md").exists()


def test_duplicate_listed_names_are_an_error(project_dir, fake):
    fake.listed = [{"Name": "Sales", "Kind": "Sheet"}, {"Name": "Sales", "Kind": "Table"}, {"Name": "Other"}]
    with pytest.raises(ProjectError, match=r"same Name .*'Sales'"):
        _discover(project_dir)


@pytest.fixture
def tenant_scope():
    with config.scope({"tenant": {"id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"}}):
        yield


def test_discover_reuses_a_matching_connection_profile_from_the_catalog(project_dir, fake, tmp_path, monkeypatch, tenant_scope):
    from spotultra.commands.requirements import datasource as datasource_cmd
    from spotultra.commands.setup import catalog as catalog_cmd
    from spotultra.commands.sources import connection as connection_cmd
    from spotultra.core import connection
    from spotultra.core.discovery import render
    from spotultra.core.project import DISCOVERY_DIR, MODEL_FILE, PROFILE_FILE

    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(tmp_path / "dot"))
    place = tmp_path / "place"
    place.mkdir()
    root = catalog_cmd.init(str(place), chosen_by_user=True)["catalog"]
    monkeypatch.setenv("SPOTULTRA_CATALOG", root)
    monkeypatch.chdir(root)
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    tenant = [{"id": "11111111-1111-1111-1111-111111111111", "displayName": "lake", "connectionDetails": {"type": "AzureDataLakeStorage", "path": "u"}}]
    connection_cmd.run("add", tenant[0]["id"], "Halverson CRM", fetch=lambda: tenant)
    home = connection.home(Path(root), tenant[0]["id"])
    summary = {
        "model_id": "disc-1",
        "notes": [],
        "tables": [{"name": "T", "rows": 2, "columns": [{"name": "Id", "type": "Text", "nulls": 0, "distinct": 2}]}],
        "joins": [],
    }
    (home / DISCOVERY_DIR).mkdir(parents=True)
    (home / DISCOVERY_DIR / "profile.json").write_text(render.to_json(summary))
    (home / PROFILE_FILE).write_text("# Source profile: via connection\n")
    stored = json.loads((home / connection.RECORD_FILE).read_text())
    stored["profile"] = {
        "profiled_utc": "2026-11-03T00:00:00Z",
        "template": "adls-csv",
        "params": {"SourceUrl": "u"},
        "workspace": "W",
        "model_id": "disc-1",
        "tables": 1,
    }
    (home / connection.RECORD_FILE).write_text(json.dumps(stored))

    (project_dir / "spotultra.yaml").write_text(f"name: Shop\nworkspace: W\nsource: {{template: adls-csv, params: {{SourceUrl: u}}}}\ndata_sources: [{crm}]\n")
    (project_dir / MODEL_FILE).unlink()
    logged = []
    result = discover.run(load(project_dir), log=logged.append)
    assert result["reused"] == tenant[0]["id"] and result["model_id"] == "disc-1" and result["tables"] == 1 and fake.calls == []
    assert (
        (project_dir / PROFILE_FILE).read_text().startswith("# Source profile: Shop")
        and (project_dir / MODEL_FILE).is_file()
        and (project_dir / DISCOVERY_DIR / "profile.json").is_file()
    )
    assert any("profile reused from connection" in line for line in logged)

    (project_dir / "spotultra.yaml").write_text(
        f"name: Shop\nworkspace: W\nsource: {{template: adls-parquet, params: {{SourceUrl: u}}}}\ndata_sources: [{crm}]\n"
    )
    (project_dir / MODEL_FILE).unlink()
    result = discover.run(load(project_dir), log=lambda s: None)
    assert "reused" not in result and fake.calls == ["deploy", "refresh"]
