import json
import textwrap
from pathlib import Path

import pytest
import yaml
from catalog_test_support import MODEL_PROJECT, WORKSPACE
from exchange_test_support import drive, replay
from pbip_test_support import published_tree

from spotultra.commands.develop.init import command as init_cmd
from spotultra.commands.requirements import datasource as datasource_cmd
from spotultra.commands.shared.publish import building, loading
from spotultra.commands.shared.session import opening
from spotultra.commands.sources import discover
from spotultra.core import connection, library, project, requirement
from spotultra.core.discovery import render
from spotultra.core.project import DISCOVERY_DIR, MODEL_FILE, PROFILE_FILE, WORK_DIR
from spotultra.errors import ProjectError, SpecError

LAKE = "https://onelake.dfs.fabric.microsoft.com/w/l/Files/silver"
CRM_ID, ERP_ID = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
SOURCES = f"""sources:
  CRM: {{template: adls-delta, params: {{SourceUrl: {LAKE}/crm}}}}
  ERP: {{template: adls-delta, params: {{SourceUrl: {LAKE}/erp}}}}
"""
MODEL = """
name: Pipeline
tables:
  Account:
    source: Account
    columns:
      Account ID: {from: AccountID, type: int64}
      Account Status: {from: StatusCode, labels: {ACT: Active, INA: Inactive}}
  Sales Order:
    source: SalesOrder
    from_source: ERP
    columns:
      Sales Order ID: {from: SalesOrderID, type: int64}
      Amount: {from: TotalAmount, type: decimal}
      Order Status: {from: OrderStatusCode, labels: {DRF: Draft, CLS: Closed}}
      Is Large: {m: '[Amount] > 1000', type: boolean}
relationships: []
"""


def _summary(tables: dict) -> dict:
    return {
        "notes": [],
        "tables": [{"name": t, "rows": 2, "source": {"Name": t}, "columns": [{"name": c, "type": "Text"} for c in cs]} for t, cs in tables.items()],
        "joins": [],
    }


PROFILES = {
    "CRM": _summary({"Account": ["AccountID", "StatusCode"], "Customer": ["CustomerID"]}),
    "ERP": _summary({"SalesOrder": ["SalesOrderID", "TotalAmount", "OrderStatusCode"], "Customer": ["ERPCustomerID"]}),
}


def _connected(catalog_root, tenant, capsys, profiled=("CRM", "ERP")) -> dict:
    found = {}
    tenant.connections = [
        {
            "id": cid,
            "displayName": name,
            "connectivityType": "ShareableCloud",
            "connectionDetails": {"type": "AzureDataLakeStorage", "path": f"{LAKE}/{name.lower()}"},
        }
        for name, cid in (("CRM", CRM_ID), ("ERP", ERP_ID))
    ]
    for name, cid in (("CRM", CRM_ID), ("ERP", ERP_ID)):
        found[name] = datasource_cmd.run("new", None, name, "delta", None, None, None, None)["data_source"]
        code, _, err = drive(["connection", "add", cid, "--data-source", name], tenant, capsys)
        assert code == 0, err
        if name not in profiled:
            continue
        home = connection.home(catalog_root, cid)
        (home / WORK_DIR / DISCOVERY_DIR).mkdir(parents=True)
        (home / WORK_DIR / DISCOVERY_DIR / "profile.json").write_text(render.to_json(PROFILES[name]))
        (home / PROFILE_FILE).write_text(f"# Source profile: {name}\n")
        stored = json.loads((home / connection.RECORD_FILE).read_text())
        stored["profile"] = {"template": "adls-delta", "params": {"SourceUrl": f"{LAKE}/{name.lower()}"}, "workspace": WORKSPACE, "model_id": None}
        (home / connection.RECORD_FILE).write_text(json.dumps(stored))
    return found


def _settings(folder, sources=SOURCES, more=""):
    (folder / "spotultra.yaml").write_text(f"project: {MODEL_PROJECT}\nname: Pipeline\nworkspace: {WORKSPACE}\n{sources}{more}")


def test_two_source_init_takes_each_source_and_connection_from_its_profile(catalog_root, tenant, capsys):
    ids = _connected(catalog_root, tenant, capsys)
    rid = requirement.create(catalog_root, "Pipeline", [ids["CRM"], ids["ERP"]])["requirement"]
    text = init_cmd.run(None, True, None, [], WORKSPACE, requirement_ref=rid)
    folder = next(p for p in (catalog_root / "projects" / "semantic-models").iterdir() if (p / "spotultra.yaml").is_file())
    written = yaml.safe_load((folder / "spotultra.yaml").read_text())
    assert "source" not in written and list(written["sources"]) == ["CRM", "ERP"]
    assert written["sources"]["ERP"] == {"template": "adls-delta", "params": {"SourceUrl": f"{LAKE}/erp"}}
    assert [(c["path"], c["connection"]) for c in written["connections"]] == [(f"{LAKE}/crm", CRM_ID), (f"{LAKE}/erp", ERP_ID)]
    assert "sources: CRM" in text and "none means CRM" in text
    resolved = project.resolve_sources(project.load(folder), templates=library.sources())
    assert set(resolved["CRM"]["expressions"]) == {"Source", "SourceUrl"} and set(resolved["ERP"]["expressions"]) == {"ERP_Source", "ERP_SourceUrl"}
    assert resolved["ERP"]["expressions"]["ERP_Source"] == "AzureStorage.DataLake(ERP_SourceUrl, [HierarchicalNavigation = true])"
    assert resolved["ERP"]["table_m"].strip() == 'DeltaLake.Table(ERP_Source{[Name = "{{Name}}"]}[Content])'

    with pytest.raises(ProjectError, match="names source WMS; this project's sources are:\nCRM\nERP"):
        init_cmd.run(None, True, ["WMS=adls-delta"], [], WORKSPACE, requirement_ref=rid, name="Third")


def test_init_gives_a_source_explicitly_and_refuses_one_it_cannot_derive(catalog_root, tenant, capsys, workbench):
    ids = _connected(catalog_root, tenant, capsys, profiled=("CRM",))
    rid = requirement.create(catalog_root, "Pipeline", [ids["CRM"], ids["ERP"]])["requirement"]
    with pytest.raises(ProjectError, match=r"data source ERP has no saved connection profile.*--template ERP=<template>"):
        init_cmd.run(str(workbench / "a"), False, None, [], WORKSPACE, requirement_ref=rid)
    init_cmd.run(str(workbench / "b"), False, ["ERP=adls-parquet"], ["ERP.SourceUrl=https://lake/erp"], WORKSPACE, requirement_ref=rid, name="B")
    held = next(workbench.rglob("B/spotultra.yaml"))
    written = yaml.safe_load(held.read_text())
    assert written["sources"]["ERP"] == {"template": "adls-parquet", "params": {"SourceUrl": "https://lake/erp"}}
    assert written["sources"]["CRM"]["template"] == "adls-delta" and len(written["connections"]) == 2


def test_init_without_a_requirement_names_sources_by_qualifier(workbench):
    init_cmd.run(str(workbench / "q"), False, ["CRM=adls-csv", "ERP=adls-delta"], ["CRM.SourceUrl=u1", "ERP.SourceUrl=u2"], WORKSPACE)
    loaded = project.load(workbench / "q")
    assert list(loaded.sources) == ["CRM", "ERP"] and loaded.source == loaded.sources["CRM"]
    with pytest.raises(ProjectError, match="with several sources, qualify each"):
        init_cmd.run(str(workbench / "r"), False, ["CRM=adls-csv", "adls-delta"], ["SourceUrl=u"], WORKSPACE)
    with pytest.raises(ProjectError, match=r"--param ERP\.<parameter> names source ERP, which no --template ERP=<template>.*given are:\nCRM"):
        init_cmd.run(str(workbench / "t"), False, ["CRM=adls-csv"], ["CRM.SourceUrl=u1", "ERP.SourceUrl=u2"], WORKSPACE)
    with pytest.raises(ProjectError, match=r"--param ERP\.<parameter> names source ERP.*given are:\n\(none named\)"):
        init_cmd.run(str(workbench / "u"), False, "adls-csv", ["SourceUrl=u", "ERP.SourceUrl=u2"], WORKSPACE)
    assert not (workbench / "t").exists() and not (workbench / "u").exists()


def test_single_source_init_is_unchanged(catalog_root, tenant, capsys, workbench):
    ids = _connected(catalog_root, tenant, capsys)
    rid = requirement.create(catalog_root, "Solo", [ids["CRM"]])["requirement"]
    init_cmd.run(str(workbench / "s"), False, "adls-csv", ["SourceUrl=u"], WORKSPACE, requirement_ref=rid)
    written = yaml.safe_load(next(workbench.rglob("Solo/spotultra.yaml")).read_text())
    assert written["source"] == {"template": "adls-csv", "params": {"SourceUrl": "u"}} and "sources" not in written and "connections" not in written


def test_two_source_build_navigates_each_source_with_labels_and_column_m(project_dir):
    _settings(project_dir)
    (project_dir / MODEL_FILE).write_text(textwrap.dedent(MODEL))
    loaded = opening.open_project(project_dir)
    folder = published_tree(building.build_model(loaded)["folder"], project_dir / "tree")
    definition = next(folder.rglob("expressions.tmdl"))
    expressions = definition.read_text()
    assert "expression Source = AzureStorage.DataLake(SourceUrl" in expressions and "expression ERP_Source = AzureStorage.DataLake(ERP_SourceUrl" in expressions
    assert f'"{LAKE}/erp" meta [IsParameterQuery = true' in expressions
    order = (definition.parent / "tables" / "Sales Order.tmdl").read_text()
    account = (definition.parent / "tables" / "Account.tmdl").read_text()
    assert 'ERP_Source{[Name = "SalesOrder"]}' in order and "Source{[Name" not in order.replace("ERP_Source{[Name", "")
    assert 'Source{[Name = "Account"]}' in account and "ERP_Source" not in account
    assert "Order Status Sort" in order and "OrderStatusCode" in order and "[Amount] > 1000" in order


def test_one_entry_sources_builds_byte_identical_to_source(project_dir):
    (project_dir / MODEL_FILE).write_text(textwrap.dedent(MODEL.replace("    from_source: ERP\n", "")))
    built = {}
    for key, given in (("source", f"source: {{template: adls-delta, params: {{SourceUrl: {LAKE}/crm}}}}\n"), ("sources", SOURCES.split("  ERP")[0])):
        _settings(project_dir, given)
        folder = Path(building.build_model(opening.open_project(project_dir))["folder"])
        built[key] = {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}
    assert built["source"] == built["sources"]


def test_an_unused_source_is_not_injected_and_an_unknown_one_is_refused(project_dir):
    _settings(project_dir)
    (project_dir / MODEL_FILE).write_text(textwrap.dedent(MODEL).split("  Sales Order:")[0] + "relationships: []\n")
    model, _ = loading.load_model(opening.open_project(project_dir))
    assert set(model.expressions) == {"Source", "SourceUrl"}
    (project_dir / MODEL_FILE).write_text(textwrap.dedent(MODEL).replace("from_source: ERP", "from_source: WMS"))
    with pytest.raises(SpecError, match="`from_source: WMS` names no source"):
        loading.load_model(opening.open_project(project_dir))


def test_check_validates_columns_against_the_source_the_table_names(project_dir):
    _settings(project_dir)
    loaded = opening.open_project(project_dir)
    (loaded.work / DISCOVERY_DIR).mkdir(parents=True, exist_ok=True)
    (loaded.work / DISCOVERY_DIR / "profile.json").write_text(json.dumps({"sources": PROFILES}))
    (project_dir / MODEL_FILE).write_text(textwrap.dedent(MODEL))
    _, warnings = loading.load_model(loaded)
    assert not [w for w in warnings if "saved profile" in w]
    wrong = MODEL.replace("source: SalesOrder", "source: Account").replace("Account ID: {from: AccountID", "Account ID: {from: ERPCustomerID")
    (project_dir / MODEL_FILE).write_text(textwrap.dedent(wrong))
    _, warnings = loading.load_model(loaded)
    assert any("table Sales Order: `source:` names a table the saved profile does not list" in w for w in warnings)
    assert any("table Account: the saved profile lists no source column ERPCustomerID" in w for w in warnings)


def test_discover_merges_each_sources_connection_profile(catalog_root, tenant, capsys, project_dir):
    ids = _connected(catalog_root, tenant, capsys)
    _settings(project_dir, more=f"data_sources: [{ids['CRM']}, {ids['ERP']}]\n")
    (project_dir / MODEL_FILE).unlink()
    tenant.calls.clear()
    result = replay(tenant, project_dir, lambda p, work: discover.run(p, work, lambda s: None), command="discover")
    assert result["reused"] == {"CRM": CRM_ID, "ERP": ERP_ID} and tenant.calls == [] and result["tables"] == 4
    profile = (project_dir / PROFILE_FILE).read_text()
    assert "# Source profile: Pipeline, source CRM" in profile and "# Source profile: Pipeline, source ERP" in profile
    draft = yaml.safe_load((project_dir / MODEL_FILE).read_text())
    assert draft["tables"]["Sales Order"] == {**draft["tables"]["Sales Order"], "source": "SalesOrder", "from_source": "ERP"}
    assert draft["tables"]["ERP Customer"]["source"] == "Customer" and "from_source" not in draft["tables"]["Customer"]
    saved = json.loads((opening.open_project(project_dir).work / DISCOVERY_DIR / "profile.json").read_text())
    assert list(saved["sources"]) == ["CRM", "ERP"]
    _, warnings = loading.load_model(opening.open_project(project_dir))
    assert not [w for w in warnings if "saved profile" in w]


def test_discover_refuses_a_source_without_a_saved_profile(catalog_root, tenant, capsys, project_dir):
    ids = _connected(catalog_root, tenant, capsys, profiled=("CRM",))
    _settings(project_dir, more=f"data_sources: [{ids['CRM']}, {ids['ERP']}]\n")
    with pytest.raises(ProjectError, match="saved profile of source\\(s\\) ERP"):
        replay(tenant, project_dir, lambda p, work: discover.run(p, work, lambda s: None), command="discover")


def test_spotultra_yaml_refuses_source_with_sources_and_bad_names(project_dir):
    _settings(project_dir, SOURCES + "source: {template: adls-csv, params: {SourceUrl: u}}\n")
    with pytest.raises(ProjectError, match="not both"):
        project.load(project_dir)
    _settings(project_dir, "sources:\n  erp-1: {template: adls-csv, params: {SourceUrl: u}}\n")
    with pytest.raises(ProjectError, match="source name erp-1 must be letters and digits"):
        project.load(project_dir)


def test_project_merge_skips_legacy_database_profile_until_repaired(catalog_root, tenant, capsys, project_dir):
    from spotultra.core.kit import names

    ids = _connected(catalog_root, tenant, capsys)
    sources = SOURCES.replace(f"template: adls-delta, params: {{SourceUrl: {LAKE}/erp}}", "template: sql, params: {Server: db, Database: erp}")
    _settings(project_dir, sources, more=f"data_sources: [{ids['CRM']}, {ids['ERP']}]\n")
    path = connection.home(catalog_root, ERP_ID) / connection.RECORD_FILE
    record = json.loads(path.read_text())
    record["connection"]["connectionDetails"].update(type="SQL", path="db;erp")
    record["profile"].update(template="sql", params={"Server": "db", "Database": "erp"}, status="ok")
    path.write_text(json.dumps(record))
    with pytest.raises(ProjectError, match=r"saved profile of source.*ERP"):
        replay(tenant, project_dir, lambda p, work: discover.run(p, work, lambda s: None), command="discover")
    proof = names.kit_settings()["inventory_provenance"]
    record["profile"][proof["field"]] = proof["current"]
    path.write_text(json.dumps(record))
    tenant.calls.clear()
    result = replay(tenant, project_dir, lambda p, work: discover.run(p, work, lambda s: None), command="discover")
    assert result["reused"] == {"CRM": CRM_ID, "ERP": ERP_ID} and not tenant.calls
