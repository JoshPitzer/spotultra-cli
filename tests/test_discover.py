import json

import pytest
from conftest import MODEL_PROJECT, SOURCES_AS_M, WORKSPACE, drive, replay

from spotultra.commands.shared import session, state
from spotultra.commands.sources import discover
from spotultra.core.discovery import models
from spotultra.errors import ProjectError, ServiceError

SOURCE = "source: {template: adls-csv, params: {SourceUrl: u}}"


class Source:
    def __init__(self):
        self.fail, self.listed = set(), [{"Name": "T"}]

    def __call__(self, query):
        kind = next((k for k in ("presence", "sample", "joins", "stats") if k in self.fail and self._is(k, query)), None)
        if kind:
            raise Exception(f"{kind} query rejected")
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


def _settings(project_dir, source=SOURCE, more=""):
    (project_dir / "spotultra.yaml").write_text(f"project: {MODEL_PROJECT}\nname: Shop\nworkspace: {WORKSPACE}\n{source}\n{more}")


@pytest.fixture
def fake(project_dir, tenant):
    source = Source()
    tenant.query = source
    _settings(project_dir)
    return source


def _changes(tenant):
    return [tool for tool, _ in tenant.calls if tool in ("deploy_item", "refresh_model")]


def _discover(tenant, project_dir, log=lambda s: None):
    return replay(tenant, project_dir, lambda project, work: discover.run(project, work, log), command="discover")


def test_discover_prints_the_model_guide_after_the_draft(project_dir, fake, tenant):
    lines = []
    _discover(tenant, project_dir, lines.append)
    assert lines[-1].startswith("## model.yaml") and "## checks.yaml" not in lines[-1] and "source template: adls-csv" in lines[-1]
    assert lines[-2].startswith("model draft: ")


def test_first_run_records_the_refresh_and_profile(project_dir, fake, tenant):
    result = _discover(tenant, project_dir)
    known = state.item(session.open_project(project_dir), "discovery")
    assert _changes(tenant) == ["deploy_item", "refresh_model"] and "resumed" not in result
    assert (known["refresh_id"], known["refresh_request_id"], known["profiled_refresh_id"]) == (101, "req-1", 101)
    assert result["model_id"] == known["item_id"] == tenant.items["Shop Discovery"]


def test_rerun_after_success_refreshes_again(project_dir, fake, tenant):
    _discover(tenant, project_dir)
    tenant.calls.clear()
    _discover(tenant, project_dir)
    assert _changes(tenant) == ["deploy_item", "refresh_model"]


def test_failed_query_after_refresh_resumes_without_deploy_or_refresh(project_dir, fake, tenant):
    fake.fail.add("stats")
    with pytest.raises(ServiceError):
        _discover(tenant, project_dir)
    assert not (project_dir / "profile.md").exists()
    fake.fail.clear()
    tenant.calls.clear()
    result = _discover(tenant, project_dir)
    assert _changes(tenant) == [] and result["resumed"] == "resumed from refresh 101"
    assert (project_dir / "profile.md").exists()
    tenant.calls.clear()
    _discover(tenant, project_dir)
    assert _changes(tenant) == ["deploy_item", "refresh_model"]


def test_changed_definition_does_not_resume(project_dir, fake, tenant):
    fake.fail.add("stats")
    with pytest.raises(ServiceError):
        _discover(tenant, project_dir)
    fake.fail.clear()
    tenant.calls.clear()
    _settings(project_dir, "source: {template: adls-csv, params: {SourceUrl: u}, sample_rows: 10}")
    _discover(tenant, project_dir)
    assert _changes(tenant) == ["deploy_item", "refresh_model"]


def test_missing_item_does_not_resume(project_dir, fake, tenant, capsys):
    fake.fail.add("stats")
    with pytest.raises(ServiceError):
        _discover(tenant, project_dir)
    fake.fail.clear()
    tenant.failures["run_queries"] = {"code": "item_not_found", "message": "gone"}
    code, _, err = drive(["discover", "-p", str(project_dir)], tenant, capsys)
    assert code == 2 and "no longer in the tenant" in err
    assert "item_id" not in state.item(session.open_project(project_dir), "discovery")
    tenant.failures.clear()
    tenant.calls.clear()
    result = _discover(tenant, project_dir)
    assert _changes(tenant) == ["deploy_item", "refresh_model"] and "resumed" not in result
    assert tenant.calls[0] == ("deploy_item", {"workspace": WORKSPACE, "type": "SemanticModel"})


@pytest.mark.parametrize(
    ("failing", "note"), [("sample", "type hints unavailable: sample query rejected"), ("presence", "type hints unavailable: presence query rejected")]
)
def test_hint_queries_are_best_effort(project_dir, fake, tenant, failing, note):
    fake.fail.add(failing)
    result = _discover(tenant, project_dir)
    assert result["notes"] == [note]
    assert note in (project_dir / "profile.md").read_text()
    assert json.loads((session.open_project(project_dir).work / "discovery" / "profile.json").read_text())["notes"] == [note]


def test_join_queries_are_best_effort(project_dir, fake, tenant, monkeypatch):
    monkeypatch.setattr(discover.joins, "candidates", lambda profiles: [("x",)])
    monkeypatch.setattr(discover.joins, "queries", lambda pairs: ['EVALUATE ROW("i", 1)'])
    fake.fail.add("joins")
    result = _discover(tenant, project_dir)
    assert result["notes"] == ["joins unavailable: joins query rejected"] and result["joins"] == 0
    assert (project_dir / "profile.md").exists()
    assert [tool for tool, _ in tenant.calls].count("run_queries") == 2


def test_duplicate_listed_names_are_an_error(project_dir, fake, tenant):
    fake.listed = [{"Name": "Sales", "Kind": "Sheet"}, {"Name": "Sales", "Kind": "Table"}, {"Name": "Other"}]
    with pytest.raises(ProjectError, match=r"same Name .*'Sales'"):
        _discover(tenant, project_dir)


def test_discover_reuses_a_matching_connection_profile_from_the_catalog(project_dir, fake, tenant, catalog_root, capsys):
    from spotultra.commands.requirements import datasource as datasource_cmd
    from spotultra.core import connection
    from spotultra.core.discovery import render
    from spotultra.core.project import DISCOVERY_DIR, MODEL_FILE, PROFILE_FILE, WORK_DIR

    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    listed = [{"id": "11111111-1111-1111-1111-111111111111", "displayName": "lake", "connectionDetails": {"type": "AzureDataLakeStorage", "path": "u"}}]
    tenant.connections = listed
    code, _, err = drive(["connection", "add", listed[0]["id"], "--data-source", "Halverson CRM"], tenant, capsys)
    assert code == 0, err
    home = connection.home(catalog_root, listed[0]["id"])
    disc = "00000000-0000-4000-8000-0000000000d9"
    summary = {
        "model_id": disc,
        "notes": [],
        "tables": [{"name": "T", "rows": 2, "columns": [{"name": "Id", "type": "Text", "nulls": 0, "distinct": 2}]}],
        "joins": [],
    }
    (home / WORK_DIR / DISCOVERY_DIR).mkdir(parents=True)
    (home / WORK_DIR / DISCOVERY_DIR / "profile.json").write_text(render.to_json(summary))
    (home / PROFILE_FILE).write_text("# Source profile: via connection\n")
    stored = json.loads((home / connection.RECORD_FILE).read_text())
    stored["profile"] = {
        "profiled_utc": "2026-11-03T00:00:00Z",
        "template": "adls-csv",
        "params": {"SourceUrl": "u"},
        "workspace": WORKSPACE,
        "model_id": disc,
        "tables": 1,
    }
    (home / connection.RECORD_FILE).write_text(json.dumps(stored))

    _settings(project_dir, more=f"data_sources: [{crm}]\n")
    (project_dir / MODEL_FILE).unlink()
    tenant.calls.clear()
    logged = []
    result = _discover(tenant, project_dir, logged.append)
    assert result["reused"] == listed[0]["id"] and result["model_id"] == disc and result["tables"] == 1 and tenant.calls == []
    assert (
        (project_dir / PROFILE_FILE).read_text().startswith("# Source profile: Shop")
        and (project_dir / MODEL_FILE).is_file()
        and (session.open_project(project_dir).work / DISCOVERY_DIR / "profile.json").is_file()
    )
    assert any("profile reused from connection" in line for line in logged)

    for own in (
        "source: {template: adls-csv, params: {SourceUrl: u}, source_m: 'Web.Contents(SourceUrl)'}",
        "source: {template: adls-parquet, params: {SourceUrl: u}}",
    ):
        _settings(project_dir, own, f"data_sources: [{crm}]\n")
        (project_dir / MODEL_FILE).unlink(missing_ok=True)
        tenant.calls.clear()
        result = _discover(tenant, project_dir)
        assert "reused" not in result and _changes(tenant) == ["deploy_item", "refresh_model"]


@pytest.mark.parametrize("given", SOURCES_AS_M, ids=[s["type"] for s in SOURCES_AS_M])
def test_discover_reuses_a_profile_made_from_a_source_file_only_while_the_source_is_the_same(catalog_root, workbench, tenant, capsys, tmp_path, given):
    import yaml

    from spotultra.commands.develop import init as init_cmd
    from spotultra.commands.requirements import datasource as datasource_cmd
    from spotultra.core import connection
    from spotultra.core.project import MODEL_FILE

    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    cid = "33333333-3333-3333-3333-333333333333"
    tenant.connections = [{"id": cid, "displayName": "reach", "connectionDetails": {"type": given["type"], "path": given["path"]}}]
    tenant.data_sources = [given["data_source"]]
    tenant.item_connections = [{"id": "ds", "connectionDetails": {"type": given["type"], "path": given["path"]}}]
    tenant.query = Source()
    assert drive(["connection", "add", cid, "--data-source", "Halverson CRM"], tenant, capsys)[0] == 0
    file = tmp_path / "source.yaml"
    file.write_text(given["text"])
    code, profiled, err = drive(["connection", "discover", cid, "--workspace", WORKSPACE, "--source-file", str(file)], tenant, capsys)
    assert code == 0, err

    folder = workbench / "p"
    init_cmd.run(str(folder), False, None, [], WORKSPACE, None, "Shop", source_file=profiled["source_file"])
    settings = folder / "spotultra.yaml"
    settings.write_text(settings.read_text() + f"data_sources: [{crm}]\n")
    tenant.calls.clear()
    result = _discover(tenant, folder)
    stored = json.loads((connection.home(catalog_root, cid) / connection.RECORD_FILE).read_text())["profile"]
    assert result["reused"] == cid and result["model_id"] == stored["model_id"] and tenant.calls == [] and (folder / MODEL_FILE).is_file()

    held = yaml.safe_load(settings.read_text())
    for changed in (
        {"table_m": held["source"]["table_m"].replace("Source", "Source ", 1)},
        {"params": {**held["source"]["params"], given["override"][0]: given["override"][1]}},
    ):
        settings.write_text(yaml.safe_dump({**held, "source": {**held["source"], **changed}}, sort_keys=False))
        (folder / MODEL_FILE).unlink()
        tenant.calls.clear()
        result = _discover(tenant, folder)
        assert "reused" not in result and _changes(tenant) == ["deploy_item", "refresh_model"]

    settings.write_text(yaml.safe_dump({**held, "source": {"template": "sql", "params": {"Server": "srv.database.windows.net", "Database": "Sales"}}}))
    tenant.calls.clear()
    assert "reused" not in _discover(tenant, folder) and _changes(tenant) == ["deploy_item", "refresh_model"]
