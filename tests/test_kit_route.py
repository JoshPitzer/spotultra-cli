import ast
import json

import pytest
import yaml
from exchange_test_support import drive
from kit_test_support import CRM, LATER, ONELAKE, REFRESHED, WS, _add, _column, _crm_kit, _fabric, _kit_of, _source, _source_cells, _tools

from spotultra import config, datafiles
from spotultra.commands.setup.catalog import command as catalog_cmd
from spotultra.commands.sources.connection import kit_items, kit_relationships, kit_state
from spotultra.core import connection, library, requirement
from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.discovery import joins as discovery_joins
from spotultra.core.discovery import render
from spotultra.core.kit import names as kit_names
from spotultra.core.kit import reach as kit_reach
from spotultra.core.kit import request as kit_request
from spotultra.core.kit import result as kit_result
from spotultra.core.profiling import entries
from spotultra.core.project import DISCOVERY_DIR, PROFILE_FILE, WORK_DIR

ERP = {
    **CRM,
    "id": "22222222-2222-2222-2222-222222222222",
    "displayName": "ERP silver",
    "connectionDetails": {"type": "AzureDataLakeStorage", "path": ONELAKE[:-3] + "erp"},
}
LAKE = {
    **CRM,
    "id": "33333333-3333-3333-3333-333333333333",
    "connectionDetails": {"type": "AzureDataLakeStorage", "path": "https://store.dfs.core.windows.net/silver/crm"},
}
WEB = {**CRM, "id": "55555555-5555-5555-5555-555555555555", "connectionDetails": {"type": "Web", "path": "https://example.com/data"}}


def test_the_notebook_holds_the_kit_cells_and_data_and_no_source_file():
    [part] = kit_items.notebook_parts()
    import base64

    document = json.loads(base64.b64decode(part["payload"]))
    rules = kit_names.notebook()
    assert part["path"] == rules["part"]
    code = [cell for cell in document["cells"] if cell["cell_type"] == "code"]
    assert [cell["metadata"]["tags"][0] for cell in code] == [entry["tag"] for entry in rules["cells"]]
    responsibilities = {"parse_memory", "profile_columns", "find_keys", "check_join", "profile_sources", "run_profile"}
    owners = {}
    for index, cell in enumerate(code):
        for node in ast.parse("".join(cell["source"])).body:
            if isinstance(node, ast.FunctionDef) and node.name in responsibilities:
                assert node.name not in owners
                owners[node.name] = index
    assert owners.keys() == responsibilities
    assert len(set(owners.values())) == len(responsibilities)
    data = json.loads(json.loads("".join(code[1]["source"]).split(" = json.loads(", 1)[1].rsplit(")", 1)[0]))
    assert set(data) == {"settings", "messages", "file_route", "spark", "store", "answers"}
    assert "version" not in data["settings"] and all("pipeline" not in str(value) for value in data["settings"].values())


def test_a_request_takes_the_catalogs_run_settings_and_reads_the_folder_where_it_is(catalog_root):
    settings = yaml.safe_load((catalog_root / catalog_layout.SETTINGS_DIR / catalog_layout.DISCOVERY_FILE).read_text())["profiling"]
    packaged = yaml.safe_load(config.data_root().joinpath(*datafiles.SETTINGS_FOLDER, "discovery.yaml").read_text())["profiling"]
    assert settings == packaged and "size_only" not in settings["budget"]
    assert settings["options"]["listed_values"] == 100
    settings["options"]["listed_values"] = 250
    held = kit_request.store("crm", "CRM silver", CRM["connectionDetails"], ["tables", "columns"])
    body = kit_request.body(
        "r-plan", WS, "lh", "crm", "abfss://w@onelake.dfs.fabric.microsoft.com/i/Files/silver/crm", settings, held, True, probe=library.probe()
    )
    assert body["budget"]["size_only"] is True and body["budget"]["joins_only"] is False and body["joins"] == []
    assert body["options"] == settings["options"] and body["options"]["listed_values"] == 250
    assert body["sources"] == [{"name": "crm", "path": "abfss://w@onelake.dfs.fabric.microsoft.com/i/Files/silver/crm", "expand": True}]
    assert body["datasets"]["delta_marker"] == "_delta_log" and body["datasets"]["formats"]["parquet"] == "parquet"
    assert body["store"] == {"connection": "crm", "name": "CRM silver", "details": CRM["connectionDetails"], "contents": ["tables", "columns"]}
    assert body["refresh"] is False and "measured" not in body
    relate = kit_request.body("r-joins", WS, "lh", "crm", "Files/x", settings, held, False, joins=[], probe=library.probe())
    assert relate["budget"]["joins_only"] is True and relate["measured"] == "Files/profiling/runs/crm-measure/result.json"


def test_discover_on_fabric_capacity_profiles_a_onelake_folder_in_place_and_pauses_after_the_plan(catalog_root, tenant, capsys):
    path = catalog_root / catalog_layout.SETTINGS_DIR / catalog_layout.DISCOVERY_FILE
    discovery = yaml.safe_load(path.read_text())
    discovery["sample_rows"] = 17
    discovery["profiling"]["budget"]["limit_scan_by_memory"] = True
    discovery["file_profiles"] = {CRM["id"]: {"Account": {"mode": "full"}, "Contact": {"mode": "preview", "max_rows": 29}}}
    path.write_text(yaml.safe_dump(discovery))
    _fabric(tenant, CRM, ERP)
    _source(tenant, capsys, CRM, "Halverson CRM")
    tenant.calls.clear()
    code, asked, err = drive(["connection", "discover", CRM["id"], "--workspace", WS], tenant, capsys, authorize=False)
    assert code == 0, err
    assert "--authorized-by-user" in asked["needs_user"]["then"] and "create the Lakehouse" in asked["needs_user"]["text"]
    assert _tools(tenant) == ["read_workspace", "list_capacities"]
    code, plan, plan_err = drive(asked["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0, plan_err
    text = plan["needs_user"]["text"]
    assert "Account (delta): planned, 2000 bytes" in text and "In all about 4000 bytes" in text
    assert plan["needs_user"]["then"][-1] == "--approved-by-user"
    assert _tools(tenant) == ["read_workspace", "list_capacities", "deploy_item", "deploy_item", "write_onelake_file", "run_item_job", "read_onelake_file"]
    assert [sent[0] for sent in tenant.sent] == ["Lakehouse", "Notebook"] and tenant.sent[0][2] == []
    assert tenant.sent[0][1] == "lh_spotultra_profiling" and tenant.sent[1][1] == "nb_spotultra_profiling"
    planned = json.loads(tenant.onelake[kit_request.request_file(kit_request.run_id(CRM["id"], "plan"))])
    assert (
        planned["sources"][0]["path"]
        == "abfss://00000000-0000-4000-8000-0000000000d1@onelake.dfs.fabric.microsoft.com/00000000-0000-4000-8000-0000000000d2/Files/silver/crm"
    )
    assert tenant.shortcuts == [] and all("exclusive" not in job for job in tenant.jobs)
    code, result, err = drive(plan["needs_user"]["then"][1:], tenant, capsys)
    assert code == 0, err
    assert _tools(tenant)[-6:] == ["write_onelake_file", "run_item_job", "read_onelake_file"] * 2 and _tools(tenant).count("deploy_item") == 2
    checks = json.loads(tenant.onelake[kit_request.request_file(kit_request.run_id(CRM["id"], "joins"))])
    assert planned["budget"]["sample_rows"] == checks["budget"]["sample_rows"] == 17
    assert planned["budget"]["limit_scan_by_memory"] is checks["budget"]["limit_scan_by_memory"] is True
    assert checks["file_profiles"] == planned["file_profiles"] == discovery["file_profiles"][CRM["id"]]
    assert set(checks["approved_reads"]) == {"account", "contact"}
    assert checks["budget"]["joins_only"] is True
    assert checks["joins"] == [{"from": "Contact", "to": "Account", "from_columns": ["AccountID"], "to_columns": ["AccountID"], "origin": "suggested"}]
    assert result["template"] == "adls-delta" and result["params"] == {"SourceUrl": ONELAKE} and result["tables"] == 2 and result["joins"] == 1
    home = connection.home(catalog_root, CRM["id"])
    profile = json.loads((home / WORK_DIR / DISCOVERY_DIR / "profile.json").read_text())
    assert [t["name"] for t in profile["tables"]] == ["Account", "Contact"] and profile["tables"][0]["source"] == {"Name": "Account"}
    assert profile["joins"] == [{"from": "Contact[AccountID]", "to": "Account[AccountID]"}]
    status = next(c for c in profile["tables"][0]["columns"] if c["name"] == "Status")
    assert status["type"] == "Text" and status["values"] == [{"value": "A", "count": 2}, {"value": "I", "count": 1}]
    assert "Account: AccountID is unique over 3 rows" in profile["notes"]
    assert (home / PROFILE_FILE).is_file() and "Contact[AccountID]" in (home / PROFILE_FILE).read_text()
    draft = (home / WORK_DIR / DISCOVERY_DIR / "model.draft.yaml").read_text()
    assert "Contact" in draft and "Account" in draft
    assert f"model draft: {home / WORK_DIR / DISCOVERY_DIR / 'model.draft.yaml'}," in err and not (home / "model.yaml").exists()
    assert "in the profiling workspace, under the human's authorization: create the Notebook" in plan_err
    assert "in the profiling workspace" not in err
    recorded = json.loads((home / connection.RECORD_FILE).read_text())["profile"]
    assert recorded["template"] == "adls-delta" and recorded["tables"] == 2 and "workspace" not in recorded
    held = kit_state.read(catalog_root)
    assert held["profiling_lakehouse"]["workspace_id"] == WS and held["profiling_notebook"]["definition_sha256"] and held["authorized_workspace"] == WS

    _add(tenant, capsys, ERP, "Halverson CRM")
    tenant.calls.clear()
    code, again, err = drive(["connection", "discover", ERP["id"]], tenant, capsys, authorize=False)
    assert code == 0, err
    assert "--approved-by-user" in again["needs_user"]["then"]
    assert _tools(tenant) == ["read_workspace", "list_capacities", "write_onelake_file", "run_item_job", "read_onelake_file"]


def test_storage_outside_onelake_is_reached_through_a_shortcut_with_the_connection(catalog_root, tenant, capsys):
    _fabric(tenant, LAKE)
    _source(tenant, capsys, LAKE, "Lake")
    code, asked, err = drive(["connection", "discover", LAKE["id"], "--workspace", WS], tenant, capsys, authorize=False)
    code, plan, err = drive(asked["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0 and "--approved-by-user" in plan["needs_user"]["then"], err
    [made] = tenant.shortcuts
    assert made["path"] == "Files/sources" and made["name"] == LAKE["id"]
    assert made["target"] == {"adlsGen2": {"location": "https://store.dfs.core.windows.net", "subpath": "/silver/crm", "connectionId": LAKE["id"]}}
    forms = entries.forms(entries.entry(catalog_root, "AzureDataLakeStorage")[1])
    _, container = kit_reach.reach(forms, "AzureDataLakeStorage", "https://store.dfs.core.windows.net/silver", LAKE["id"], "README")
    assert container["adlsGen2"]["subpath"] == "/silver" and container["adlsGen2"]["location"] == "https://store.dfs.core.windows.net"
    sent = json.loads(tenant.onelake[kit_request.request_file(kit_request.run_id(LAKE["id"], "plan"))])
    assert sent["sources"][0]["path"] == f"Files/sources/{LAKE['id']}"


def test_a_connection_type_without_a_profiling_entry_is_refused_on_fabric_capacity(catalog_root, tenant, capsys):
    _fabric(tenant, WEB)
    _source(tenant, capsys, WEB, "Web feed")
    readme = catalog_root / catalog_layout.PROFILING_DIR / catalog_layout.README_FILE
    code, _, err = drive(["connection", "discover", WEB["id"], "--workspace", WS], tenant, capsys)
    assert code == 2 and "no profiling source file covers the connection type Web" in err and str(readme) in err
    assert "deploy_item" not in _tools(tenant)


def test_the_result_maps_onto_the_profile_and_lists_a_columns_values_only_when_all_are_listed():
    measured = _crm_kit()({"run_id": "r", "budget": {"size_only": False, "joins_only": False}, "joins": [], "store": {"connection": "c"}, "refresh": False})
    stage = _column("account", 3, "Stage", "string", "string", 7, "A", "G")
    measured["columns"].append({k: v for k, v in stage.items() if k != "listed"})
    measured["values"] += [{"source": "account", "column_name": "Stage", "value": v, "count": 1} for v in "ABCDE"]
    profile = kit_result.profile(measured, "Name")
    columns = {c["name"]: c for c in profile["tables"][0]["columns"]}
    assert columns["Status"]["values"] == [{"value": "A", "count": 2}, {"value": "I", "count": 1}] and columns["Stage"]["values"] is None
    assert "threshold for listing distinct values: 250" in render.markdown("Shop", profile, 250) and profile["joins"] == []
    assert kit_result.native("decimal(18,2)") == "Decimal" and kit_result.native("timestamp_ntz") == "DateTime" and kit_result.native("array<int>") == "Any"
    measured["tables"][1]["status"] = "failed"
    measured["tables"][1]["error"] = "boom"
    assert kit_result.profile(measured, "Name")["unreadable"] == [{"name": "Contact", "failed": [{"contribution": "Profiling", "message": "boom"}]}]


def test_relationships_are_candidates_by_value_not_by_name_and_drafted_only_on_measured_evidence(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    tenant.kit = _kit_of(
        [("account", "Account", 3), ("crmuser", "CRMUser", 4), ("industry", "Industry", 2), ("orderline", "OrderLine", 40)],
        [
            _column("account", 1, "AccountID", "int", "numeric", 3, "1", "3"),
            _column("account", 2, "OwnerUserID", "int", "numeric", 2, "1", "4"),
            _column("account", 3, "IndustryCode", "string", "string", 2, "A", "B", [["A", 2], ["B", 1]]),
            _column("account", 4, "LineNumber", "int", "numeric", 2, "1", "2"),
            _column("crmuser", 1, "CRMUserID", "int", "numeric", 4, "1", "4"),
            _column("crmuser", 2, "UserLogin", "string", "string", 4, "a", "d"),
            _column("industry", 1, "Code", "string", "string", 2, "A", "B", [["A", 1], ["B", 1]]),
            _column("orderline", 1, "OrderLineID", "int", "numeric", 40, "1", "40"),
        ],
        [{"source": "crmuser", "columns": "CRMUserID"}],
        {("Account", "OwnerUserID", "CRMUser", "CRMUserID"): 0.5, ("Account", "LineNumber", "OrderLine", "OrderLineID"): 0.05},
    )
    _source(tenant, capsys, CRM, "Halverson CRM")
    plan = _until_plan(tenant, capsys, ["connection", "discover", CRM["id"], "--workspace", WS])
    code, result, err = drive(plan["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0, err
    checks = json.loads(tenant.onelake[kit_request.request_file(kit_request.run_id(CRM["id"], "joins"))])["joins"]
    asked = {(j["from"], j["from_columns"][0], j["to"], j["to_columns"][0]) for j in checks}
    assert {("Account", "OwnerUserID", "CRMUser", "CRMUserID"), ("Account", "IndustryCode", "Industry", "Code")} <= asked
    assert ("Account", "OwnerUserID", "CRMUser", "UserLogin") not in asked
    home = connection.home(catalog_root, CRM["id"])
    profile = json.loads((home / WORK_DIR / DISCOVERY_DIR / "profile.json").read_text())
    sparse = {"from": "Account[LineNumber]", "to": "OrderLine[OrderLineID]", "sparse": 0.05}
    assert profile["joins"] == [{"from": "Account[OwnerUserID]", "to": "CRMUser[CRMUserID]"}, sparse] and result["joins"] == 2
    assert any("Account[IndustryCode] -> Industry[Code]" in note and "2 distinct keys find no row" in note for note in profile["notes"])
    sparse_note = "drafted inactive: it references under 0.1"
    assert any(note.startswith("Account[LineNumber] -> OrderLine[OrderLineID]") and sparse_note in note for note in profile["notes"])
    shown = (home / PROFILE_FILE).read_text()
    assert "- Account[LineNumber] -> OrderLine[OrderLineID] (drafted inactive: references 0.05 of the target's keys)" in shown
    draft = (home / WORK_DIR / DISCOVERY_DIR / "model.draft.yaml").read_text()
    assert "  - Account[Line Number] -> Order Line[Order Line ID] inactive  # references 0.05 of the target's keys, under 0.1" in draft


@pytest.mark.parametrize("orphans,expected", [(0, "verified"), (2, "failed")])
def test_fabric_file_discovery_checks_a_documented_pair(catalog_root, tenant, capsys, orphans, expected):
    _fabric(tenant, CRM)
    _source(tenant, capsys, CRM, "Sales")
    kit = _kit_of(
        [("orders", "Orders", 4), ("customers", "Customers", 2)],
        [_column("orders", 1, "Buyer", "int", "numeric", 2), _column("customers", 1, "ID", "int", "numeric", 2)],
        [],
        {},
    )
    sent = []

    def run(req):
        result = kit(req)
        if req["budget"]["joins_only"]:
            sent.extend(req["joins"])
            for row in result["relationships"]:
                row.update(outcome="checked", parent_key_verified=True, to_duplicate_keys=0, matched_rows=4 - orphans)
        return result

    tenant.kit = run
    expression, source = "Orders[Buyer] -> Customers[ID]", "Sales handbook p. 12"
    plan = _until_plan(tenant, capsys, ["connection", "discover", CRM["id"], "--workspace", WS, "--relationship", expression, source])
    code, result, err = drive(plan["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0, err
    assert sent == [{"from": "Orders", "from_columns": ["Buyer"], "to": "Customers", "to_columns": ["ID"], "origin": "documented"}]
    [evidence] = result["documented_relationships"]
    assert evidence["status"] == expected and evidence["source"] == source and evidence["relationship"] == expression
    assert result["joins"] == (1 if expected == "verified" else 0)


def test_the_files_routes_candidates_and_types_are_unchanged_by_the_rules_the_source_route_shares():
    columns = [
        _column("account", 1, "AccountID", "int", "numeric", 3),
        _column("account", 2, "OwnerUserID", "int", "numeric", 2),
        _column("account", 3, "IndustryCode", "string", "string", 2),
        _column("account", 4, "LineNumber", "int", "numeric", 2),
        _column("crmuser", 1, "CRMUserID", "int", "numeric", 4),
        _column("crmuser", 2, "UserLogin", "string", "string", 4),
        _column("industry", 1, "Code", "string", "string", 2),
        _column("orderline", 1, "OrderLineID", "int", "numeric", 40),
    ]
    kits = (
        _crm_kit(),
        _kit_of([("account", "Account", 3), ("crmuser", "CRMUser", 4), ("industry", "Industry", 2), ("orderline", "OrderLine", 40)], columns, [], {}),
    )
    given = {"run_id": "r", "budget": {"size_only": False, "joins_only": False}, "joins": [], "store": {"connection": "c"}, "refresh": False}
    found = [[(t["name"], c["name"], kt["name"], kc["name"], score) for t, c, kt, kc, score in kit_relationships.candidates(kit(given))] for kit in kits]
    assert found == [
        [("Contact", "AccountID", "Account", "AccountID", 7)],
        [
            ("Account", "OwnerUserID", "CRMUser", "CRMUserID", 3),
            ("Account", "IndustryCode", "Industry", "Code", 2),
            ("Account", "LineNumber", "OrderLine", "OrderLineID", 3),
        ],
    ]
    cells = _source_cells()
    spark = ["string", "int", "bigint", "smallint", "tinyint", "float", "double", "decimal(18,2)", "boolean", "timestamp", "timestamp_ntz", "date", "binary"]
    spark += ["array<int>", "map<string,int>", "struct<a:int>", "void", "variant"]
    assert all(kit_result.native(t, cells["file_type_class"](t)) == kit_result.native(t) for t in spark)


def test_a_tie_that_measurement_cannot_break_drafts_nothing_coverage_breaks_one_and_a_sparse_key_is_drafted_inactive():
    key = {"name": "ID"}
    pairs = [
        ({"name": "Order"}, {"name": "ProductID"}, {"name": "Product"}, key, 3),
        ({"name": "Order"}, {"name": "ProductID"}, {"name": "Item"}, key, 3),
        ({"name": "Order"}, {"name": "ProductID"}, {"name": "Other"}, key, 1),
    ]
    assert discovery_joins.chosen(pairs, [0, 1, 2], {0: 1.0, 1: 0.4, 2: 1.0}) == ([{"from": "Order[ProductID]", "to": "Product[ID]"}], {})
    assert discovery_joins.chosen(pairs, [0, 1, 2], {0: 0.4, 1: 0.4, 2: 1.0}) == ([], {0: "tied", 1: "tied"})
    assert discovery_joins.chosen(pairs, [0, 1], None) == ([], {0: "tied", 1: "tied"})
    assert discovery_joins.chosen(pairs, [0, 1, 2], {0: 0.05, 1: 0.4, 2: 1.0}) == ([{"from": "Order[ProductID]", "to": "Item[ID]"}], {0: "covered_better"})
    sparse = {"from": "Order[ProductID]", "to": "Product[ID]", "sparse": 0.05}
    assert discovery_joins.chosen(pairs, [0, 2], {0: 0.05, 2: 0.02}) == ([sparse], {2: "named_better"})
    assert discovery_joins.chosen(pairs, [0, 1, 2], {0: 0.05, 1: 0.06, 2: 0.02}) == ([], {2: "named_better", 0: "tied", 1: "tied"})


def test_a_workspace_given_by_its_id_is_recorded_on_the_requirement_only_once_it_answered(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    _source(tenant, capsys, CRM, "Halverson CRM")
    parent = requirement.find(catalog_root, "Sales")
    tenant.failures["read_workspace"] = {"code": "operation_failed", "message": "The provided workspace was not found"}
    code, _, err = drive(["connection", "discover", CRM["id"], "--workspace", WS], tenant, capsys)
    assert code == 2 and "not found" in err and requirement.workspace(parent).get("id") != WS
    tenant.failures.clear()
    plan = _until_plan(tenant, capsys, ["connection", "discover", CRM["id"], "--workspace", WS])
    assert requirement.workspace(parent).get("id") != WS
    code, _, err = drive(plan["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0 and requirement.workspace(parent).get("id") == WS, err


def test_settings_an_earlier_catalog_lacks_are_named_and_catalog_init_adds_only_those(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    _source(tenant, capsys, CRM, "Halverson CRM")
    path = catalog_root / catalog_layout.SETTINGS_DIR / catalog_layout.DISCOVERY_FILE
    held = yaml.safe_load(path.read_text())
    del held["profiling"]["options"]["approx_rsd"]
    held["profiling"]["options"]["top_values"] = 5
    held["profiling"]["budget"]["memory_share"] = 0.25
    path.write_text(yaml.safe_dump(held))
    code, _, err = drive(["connection", "discover", CRM["id"], "--workspace", WS], tenant, capsys)
    assert code == 2 and "profiling.options.approx_rsd" in err and "top_values" not in err and "`spotultra catalog init`," in err
    assert "deploy_item" not in _tools(tenant)
    manifest = catalog_root / catalog_layout.PROFILING_DIR / catalog_layout.PROFILING_SHIPPED_DIR / catalog_layout.PROFILING_MANIFEST
    manifest.write_text('{"connectors": {}}')
    code, _, err = drive(["connection", "discover", CRM["id"], "--workspace", WS], tenant, capsys)
    assert code == 2 and str(manifest) in err and "is not the one this SpotUltra ships" in err and "`spotultra catalog init`," in err
    done = catalog_cmd.init()
    assert done["added"] == [f"{path}: profiling.options.approx_rsd"] and done["refreshed"] == [str(manifest)]
    _until_plan(tenant, capsys, ["connection", "discover", CRM["id"], "--workspace", WS])
    sent = json.loads(tenant.onelake[kit_request.request_file(kit_request.run_id(CRM["id"], "plan"))])
    assert "top_values" not in sent["options"] and sent["budget"]["memory_share"] == 0.25 and "approx_rsd" in sent["options"]


def test_existing_catalog_memory_share_alone_does_not_enable_a_cap(catalog_root):
    from spotultra.commands.sources.connection import kit_route

    path = catalog_root / catalog_layout.SETTINGS_DIR / catalog_layout.DISCOVERY_FILE
    discovery = yaml.safe_load(path.read_text())
    assert discovery["profiling"]["budget"].pop("limit_scan_by_memory") is False
    discovery["profiling"]["budget"]["memory_share"] = 0.25
    planned = kit_route._run_settings(catalog_root, discovery)["budget"]
    assert planned["limit_scan_by_memory"] is False and planned["memory_share"] == 0.25


def _until_plan(tenant, capsys, argv):
    code, asked, err = drive(argv, tenant, capsys, authorize=False)
    assert code == 0, err
    if "only to describe itself" not in asked["needs_user"]["text"]:
        code, asked, err = drive(asked["needs_user"]["then"][1:], tenant, capsys, authorize=False)
        assert code == 0, err
    return asked


def test_approval_given_before_the_plan_was_shown_still_pauses_after_the_plan(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    _source(tenant, capsys, CRM, "Halverson CRM")
    plan = _until_plan(tenant, capsys, ["connection", "discover", CRM["id"], "--workspace", WS, "--approved-by-user"])
    assert "Account (delta): planned" in plan["needs_user"]["text"]
    assert _tools(tenant).count("run_item_job") == 1 and not (connection.home(catalog_root, CRM["id"]) / PROFILE_FILE).exists()
    code, result, err = drive(plan["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0 and result["tables"] == 2, err
    assert _tools(tenant).count("run_item_job") == 3


def test_another_fabric_workspace_than_the_recorded_one_is_refused(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    _source(tenant, capsys, CRM, "Halverson CRM")
    _until_plan(tenant, capsys, ["connection", "discover", CRM["id"], "--workspace", WS])
    other = "00000000-0000-4000-8000-0000000000a9"
    tenant.workspace = {**tenant.workspace, "id": other}
    tenant.calls.clear()
    code, _, err = drive(["connection", "discover", CRM["id"], "--workspace", other], tenant, capsys)
    assert code == 2 and f"profiles in one Fabric workspace, {WS}" in err and f"--workspace {other} is another" in err
    assert "deploy_item" not in _tools(tenant) and kit_state.read(catalog_root)["profiling_lakehouse"]["workspace_id"] == WS


def test_a_files_form_with_neither_read_nor_shortcut_is_a_reported_problem(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    _source(tenant, capsys, CRM, "Halverson CRM")
    user = catalog_root / catalog_layout.PROFILING_DIR / catalog_layout.PROFILING_USER_DIR / catalog_layout.PROFILING_MANIFEST
    user.write_text(
        json.dumps({"connectors": {"AzureDataLakeStorage": {"files": [{"path": "https://onelake.dfs.fabric.microsoft.com/{rest}"}], "proven": False}}})
    )
    code, _, err = drive(["connection", "discover", CRM["id"], "--workspace", WS], tenant, capsys)
    assert code == 2 and "connectors.AzureDataLakeStorage.files.0: should hold exactly one of:\nread\nshortcut" in err
    assert "deploy_item" not in _tools(tenant)


def _profiled(tenant, capsys, catalog_root, given):
    plan = _until_plan(tenant, capsys, ["connection", "discover", given["id"], "--workspace", WS])
    code, result, err = drive(plan["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0, err
    return result


def _requested(tenant, step):
    return json.loads(tenant.onelake[kit_request.request_file(kit_request.run_id(CRM["id"], step))])


def test_a_stored_profile_is_shown_with_its_refresh_time_and_reused_without_reading_the_source(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    _source(tenant, capsys, CRM, "Halverson CRM")
    first = _profiled(tenant, capsys, catalog_root, CRM)
    assert first["status"] == "ok" and _requested(tenant, "plan")["store"]["contents"] == ["tables", "columns", "keys", "relationships", "values"]
    home = connection.home(catalog_root, CRM["id"])
    written = (home / PROFILE_FILE).read_text()
    (home / PROFILE_FILE).unlink()
    tenant.calls.clear()
    code, asked, err = drive(["connection", "discover", CRM["id"]], tenant, capsys, authorize=False)
    assert code == 0, err
    text = asked["needs_user"]["text"]
    assert f"already stored in the profiling lakehouse, refreshed {REFRESHED}: 2 tables, complete" in text
    assert asked["needs_user"]["then"][-1] == "--approved-by-user" and text.rstrip().splitlines()[-2].endswith(f"discover {CRM['id']} --json --refresh")
    assert _tools(tenant) == ["read_workspace", "list_capacities", "write_onelake_file", "run_item_job", "read_onelake_file"]
    assert _requested(tenant, "plan")["refresh"] is False
    code, result, err = drive(asked["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0, err
    assert "run_item_job" not in _tools(tenant)[5:] and "create_shortcut" not in _tools(tenant)
    assert result["tables"] == 2 and result["joins"] == 1 and result["status"] == "ok"
    assert (home / PROFILE_FILE).read_text() == written
    tenant.calls.clear()
    code, plan, err = drive(["connection", "discover", CRM["id"], "--refresh"], tenant, capsys, authorize=False)
    assert code == 0 and "only to describe itself" in plan["needs_user"]["text"], err
    assert _requested(tenant, "plan")["refresh"] is True
    code, result, err = drive(plan["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0 and result["tables"] == 2, err
    assert _tools(tenant).count("run_item_job") == 3 and _requested(tenant, "joins")["measured"] == kit_request.result_file(
        kit_request.run_id(CRM["id"], "measure")
    )


def test_a_partial_profile_is_shown_as_partial_in_the_pause_the_profile_and_the_record(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    tenant.kit = _crm_kit("partial")
    _source(tenant, capsys, CRM, "Halverson CRM")
    result = _profiled(tenant, capsys, catalog_root, CRM)
    home = connection.home(catalog_root, CRM["id"])
    assert result["status"] == "partial" and json.loads((home / connection.RECORD_FILE).read_text())["profile"]["status"] == "partial"
    assert "This profile is partial, not complete: 1 of 2 tables could not be profiled" in (home / PROFILE_FILE).read_text()
    code, asked, err = drive(["connection", "discover", CRM["id"]], tenant, capsys, authorize=False)
    assert code == 0 and "2 tables, partial: 1 of them could not be profiled, so it is not a complete profile" in asked["needs_user"]["text"], err


def test_every_pass_relates_and_stores_even_with_no_relationship_to_measure(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    tenant.kit = _kit_of([("account", "Account", 3)], [_column("account", 1, "AccountID", "int", "numeric", 3, "1", "3")], [], {})
    _source(tenant, capsys, CRM, "Halverson CRM")
    result = _profiled(tenant, capsys, catalog_root, CRM)
    assert result["joins"] == 0 and _requested(tenant, "joins")["joins"] == [] and _tools(tenant).count("run_item_job") == 3


def test_a_partial_refresh_over_a_complete_profile_says_the_complete_one_is_kept_and_the_pause_says_both(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    _source(tenant, capsys, CRM, "Halverson CRM")
    _profiled(tenant, capsys, catalog_root, CRM)
    tenant.kit.status = "partial"
    code, plan, err = drive(["connection", "discover", CRM["id"], "--refresh"], tenant, capsys, authorize=False)
    code, result, err = drive(plan["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    home = connection.home(catalog_root, CRM["id"])
    assert code == 0 and result["status"] == "partial" and "This profile is partial, not complete" in (home / PROFILE_FILE).read_text(), err
    assert f"keeps the earlier complete profile of this connection, refreshed {REFRESHED}, as its stored profile: this refresh ended partial" in err
    code, asked, err = drive(["connection", "discover", CRM["id"]], tenant, capsys, authorize=False)
    text = asked["needs_user"]["text"]
    assert f"refreshed {REFRESHED}: 2 tables, complete. The latest refresh, at {LATER}, ended partial" in text
    code, result, err = drive(asked["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0 and result["status"] == "ok" and "keeps the earlier complete profile" not in err, err


def test_a_record_the_lakehouse_cannot_read_is_named_with_the_way_to_rewrite_it(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    inner, damaged = tenant.kit, "Files/profiles/AzureDataLakeStorage/22222222-2222-2222-2222-222222222222/source.json"
    tenant.kit = lambda request: {**inner(request), "skipped": [damaged], "index_error": "RuntimeError: no room"}
    _source(tenant, capsys, CRM, "Halverson CRM")
    plan = _until_plan(tenant, capsys, ["connection", "discover", CRM["id"], "--workspace", WS])
    code, _, err = drive(plan["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0 and f"the profiling lakehouse holds {damaged}, which cannot be read" in err and "--refresh" in err, err
    assert "the profile is stored, but Files/profiles/index.json could not be rewritten (RuntimeError: no room)" in err


def test_the_connection_listing_and_the_catalog_report_say_a_profile_is_partial(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    tenant.kit = _crm_kit("partial")
    _source(tenant, capsys, CRM, "Halverson CRM")
    _profiled(tenant, capsys, catalog_root, CRM)
    [listed] = drive(["connection"], tenant, capsys)[1]
    assert listed["profile"]["status"] == "partial"
    code, report, err = drive(["catalog"], tenant, capsys)
    found = [c for r in report["state"]["requirements"] for s in r["data_sources"] for c in s["connections"]]
    assert code == 0 and [c["profile_status"] for c in found] == ["partial"], err


def test_an_older_catalogs_shipped_manifest_is_refused_and_plain_init_brings_the_structures_leaving_recorded_state(catalog_root, tenant, capsys):
    _fabric(tenant, CRM)
    tenant.kit = _crm_kit("partial")
    _source(tenant, capsys, CRM, "Halverson CRM")
    _profiled(tenant, capsys, catalog_root, CRM)
    home = catalog_root / catalog_layout.PROFILING_DIR
    shipped, user, state = (home / "shipped" / "manifest.json"), (home / "user" / "manifest.json"), kit_state.path(catalog_root)
    older = json.loads(shipped.read_text())
    older.pop("structures")
    shipped.write_text(json.dumps(older))
    user.write_text(json.dumps({"structures": {"lean": {"tables": {"holds": "rows"}}}, "connectors": {}}))
    held = {path: path.read_text() for path in (user, state)}
    code, _, err = drive(["connection", "discover", CRM["id"]], tenant, capsys)
    assert code == 2 and str(shipped) in err and "Run `spotultra catalog init`" in err, err
    catalog_install.create()
    assert "structures" in json.loads(shipped.read_text()) and {path: path.read_text() for path in (user, state)} == held
    _add(tenant, capsys, CRM, "Halverson CRM")
    assert json.loads((connection.home(catalog_root, CRM["id"]) / connection.RECORD_FILE).read_text())["profile"]["status"] == "partial"


def test_project_discovery_and_connection_profile_publish_identical_files(catalog_root, project_dir, tenant, capsys):
    from exchange_test_support import replay

    from spotultra.commands.sources import discover
    from spotultra.commands.sources.connection import context
    from spotultra.core.project import PROJECT_FILE

    _fabric(tenant, CRM)
    _source(tenant, capsys, CRM, "Halverson CRM")
    result = _profiled(tenant, capsys, catalog_root, CRM)
    connection_dir = connection.home(catalog_root, CRM["id"])
    record = json.loads((connection_dir / connection.RECORD_FILE).read_text())
    name = context.project_name(context.source_name(catalog_root, record), CRM["id"])
    path = project_dir / PROJECT_FILE
    config = yaml.safe_load(path.read_text())
    config.update(name=name, data_sources=[record["data_source"]], source={"template": result["template"], "params": result["params"]})
    path.write_text(yaml.safe_dump(config))
    tenant.calls.clear()
    reused = replay(tenant, project_dir, lambda project, work: discover.run(project, work, lambda line: None), "discover")
    assert reused["reused"] == CRM["id"] and not tenant.calls
    for output in (PROFILE_FILE, f"{WORK_DIR}/{DISCOVERY_DIR}/profile.json", f"{WORK_DIR}/{DISCOVERY_DIR}/model.draft.yaml"):
        assert (project_dir / output).read_bytes() == (connection_dir / output).read_bytes()


def test_files_refresh_retries_record_publication_without_rerunning_notebooks(catalog_root, tenant, capsys, monkeypatch):
    from spotultra.core import raw
    from spotultra.errors import ProjectError

    _fabric(tenant, CRM)
    _source(tenant, capsys, CRM, "Halverson CRM")
    plan = _until_plan(tenant, capsys, ["connection", "discover", CRM["id"], "--workspace", WS, "--refresh"])
    argv = plan["needs_user"]["then"][1:]
    home = connection.home(catalog_root, CRM["id"])
    work = home / WORK_DIR / DISCOVERY_DIR
    record = home / connection.RECORD_FILE
    paths = [home / PROFILE_FILE, work / "profile.json", work / "model.draft.yaml"]
    before = record.read_bytes()
    write_json = raw.write_json

    def interrupt(path, value):
        if path == record and "profile" in value:
            raise ProjectError("fixture publication interrupted")
        write_json(path, value)

    with monkeypatch.context() as mp:
        mp.setattr(raw, "write_json", interrupt)
        code, _, err = drive(argv, tenant, capsys)
    assert code == 2 and "fixture publication interrupted" in err
    assert record.read_bytes() == before and not any(path.exists() for path in paths)
    tenant.calls.clear()
    code, result, err = drive(argv, tenant, capsys)
    assert code == 0 and result["status"] == "ok" and all(path.is_file() for path in paths), err
    assert not any(tool in {"run_item_job", "deploy_item"} for tool, _ in tenant.calls)
