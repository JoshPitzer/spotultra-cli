import json
import shutil
from pathlib import Path

import pytest
import yaml
from catalog_test_support import SOURCES_AS_M, TENANT
from exchange_test_support import drive, serving
from pbip_test_support import published_tree

from spotultra.cli import parser as cli_parser
from spotultra.cli import reference as cli_reference
from spotultra.commands.requirements import datasource as datasource_cmd
from spotultra.commands.setup.catalog import command as catalog_cmd
from spotultra.commands.shared import workspaces
from spotultra.commands.sources.connection import tenant_work
from spotultra.core import connection, library, pbip, requirement
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import mapping as catalog_mapping
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.discovery import models
from spotultra.core.project import DISCOVERY_DIR, MODEL_FILE, PROBE_DIR, PROFILE_FILE, WORK_DIR
from spotultra.errors import NeedsUser, ProjectError

LISTED = [
    {
        "id": "11111111-1111-1111-1111-111111111111",
        "displayName": "HF-CRM",
        "connectivityType": "ShareableCloud",
        "connectionDetails": {"type": "SQL", "path": "server.database.windows.net,1433;CRM"},
        "credentialDetails": {"credentialType": "OAuth2", "singleSignOnType": "None"},
        "privacyLevel": "Organizational",
    },
    {
        "id": "22222222-2222-2222-2222-222222222222",
        "displayName": "crm lake",
        "connectivityType": "ShareableCloud",
        "connectionDetails": {"type": "AzureDataLakeStorage", "path": "https://lake.dfs.core.windows.net/silver/crm"},
    },
]
WS = "00000000-0000-4000-8000-0000000000a3"
OTHER_CONNECTION = "00000000-0000-4000-8000-0000000000a4"
REPLACED = "00000000-0000-4000-8000-0000000000e1"
UNKNOWN = "99999999-9999-9999-9999-999999999999"


def _home(root, connection_id):
    return root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR / connection_id


def _add(tenant, capsys, connection_id, data_source):
    code, printed, err = drive(["connection", "add", connection_id, "--data-source", data_source], tenant, capsys)
    assert code == 0, err
    root = catalog_roots.catalog_root()
    if not requirement.naming(root, printed["data_source"]):
        requirement.create(root, "Sales", [printed["data_source"]])
    return printed


def _tools(tenant):
    return [tool for tool, _ in tenant.calls]


def test_add_stores_the_tenant_record_verbatim_and_maps_it_to_the_data_source(catalog_root, tenant, capsys):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    tenant.connections = LISTED
    assert drive(["connection"], tenant, capsys)[1] == []
    stored = _add(tenant, capsys, LISTED[0]["id"], "crm")
    home = _home(catalog_root, LISTED[0]["id"])
    on_disk = json.loads((home / connection.RECORD_FILE).read_text())
    assert on_disk["connection"] == LISTED[0] and on_disk["data_source"] == crm and on_disk["tenant_id"] == TENANT and on_disk["observed_utc"].endswith("Z")
    assert stored["connection_id"] == LISTED[0]["id"] and "Halverson CRM now has this connection" in stored["next"]
    assert tenant.calls == [("read_connections", {})] and (home / WORK_DIR / "run" / "run.json").is_file()
    assert catalog_mapping.mapping(catalog_root)[crm]["connections"] == {TENANT: [LISTED[0]["id"]]}
    _add(tenant, capsys, LISTED[1]["id"], crm)
    assert catalog_mapping.mapping(catalog_root)[crm]["connections"] == {TENANT: [LISTED[0]["id"], LISTED[1]["id"]]}
    listed = drive(["connection"], tenant, capsys)[1]
    assert [c["connection"] for c in listed] == sorted(c["id"] for c in LISTED)
    assert listed[0] == {
        "connection": LISTED[0]["id"],
        "name": "HF-CRM",
        "type": "SQL",
        "path": LISTED[0]["connectionDetails"]["path"],
        "credential": "OAuth2",
        "data_source": "Halverson CRM",
        "observed_utc": on_disk["observed_utc"],
        "templates": {"sql": ["Server", "Database"]},
        "probe": None,
        "profile": None,
    }
    assert datasource_cmd.run(None, None, None, None, None, None, None, None)[0]["connections"] == 2
    again = _add(tenant, capsys, LISTED[0]["id"], "Halverson CRM")
    assert again["observed_utc"] >= on_disk["observed_utc"] and catalog_mapping.mapping(catalog_root)[crm]["connections"] == {
        TENANT: [LISTED[0]["id"], LISTED[1]["id"]]
    }
    assert catalog_cmd.status()["counts"][f"{catalog_layout.DATA_SOURCES_DIR}/{catalog_layout.CONNECTIONS_DIR}"] == 2


def test_add_refuses_unknown_connections_missing_arguments_and_a_second_data_source(catalog_root, tenant, capsys):
    datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)
    erp = datasource_cmd.run("new", None, "ERP", "relational", None, None, None, None)["data_source"]
    tenant.connections = LISTED
    for argv, message in (
        (["connection", "add", "--data-source", "Halverson CRM"], "connection add needs the connection's GUID"),
        (["connection", "add", LISTED[0]["id"]], "needs --data-source"),
        (["connection", "add", LISTED[0]["id"], "--data-source", "MES"], "no data source is called 'MES'"),
    ):
        code, _, err = drive(argv, tenant, capsys)
        assert code == 2 and message in err
    assert tenant.calls == []
    code, _, err = drive(["connection", "add", UNKNOWN, "--data-source", "Halverson CRM"], tenant, capsys)
    assert code == 2 and f"the tenant lists no connection with the GUID {UNKNOWN}" in err
    assert not _home(catalog_root, UNKNOWN).exists()
    _add(tenant, capsys, LISTED[0]["id"], "Halverson CRM")
    code, _, err = drive(["connection", "add", LISTED[0]["id"], "--data-source", erp], tenant, capsys)
    assert code == 2 and "for data source Halverson CRM" in err and "nothing was changed" in err
    assert catalog_mapping.mapping(catalog_root)[erp]["connections"] == {}


def test_add_restores_a_lost_mapping_entry_from_the_data_source_the_connections_record_names(catalog_root, tenant, capsys):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    erp = datasource_cmd.run("new", None, "ERP", "relational", None, None, None, None)["data_source"]
    tenant.connections = LISTED
    _add(tenant, capsys, LISTED[0]["id"], crm)
    _add(tenant, capsys, LISTED[1]["id"], erp)
    held = catalog_mapping.mapping(catalog_root)
    catalog_mapping.write_mapping(catalog_root, {})
    _add(tenant, capsys, LISTED[1]["id"], erp)
    code, _, err = drive(["connection", "add", LISTED[0]["id"], "--data-source", erp], tenant, capsys)
    assert code == 2 and f"recorded in {_home(catalog_root, LISTED[0]['id']) / connection.RECORD_FILE} for data source Halverson CRM ({crm})" in err
    assert catalog_mapping.mapping(catalog_root) == {erp: held[erp]}
    assert json.loads((_home(catalog_root, LISTED[0]["id"]) / connection.RECORD_FILE).read_text())["data_source"] == crm
    code, printed, err = drive(["connection", "add", LISTED[0]["id"]], tenant, capsys)
    assert code == 0 and printed["data_source"] == crm and "Halverson CRM now has this connection" in printed["next"], err
    assert catalog_mapping.mapping(catalog_root) == held


def test_re_adding_a_recorded_connection_keeps_every_key_the_add_does_not_own(catalog_root, tenant, capsys):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    tenant.connections = LISTED
    _add(tenant, capsys, LISTED[0]["id"], crm)
    path = _home(catalog_root, LISTED[0]["id"]) / connection.RECORD_FILE
    kept = {
        "probe": {"probed_utc": "2026-01-01T00:00:00Z", "entries": 3, "formats": {"delta": 3}},
        "profile": {"profiled_utc": "2026-01-02T00:00:00Z", "template": "adls-delta", "params": {"SourceUrl": "u"}, "tables": 8},
        "added_later": [1, {"nested": True}],
    }
    record = {**json.loads(path.read_text()), **kept}
    path.write_text(json.dumps(record))
    catalog_mapping.write_mapping(catalog_root, {})
    tenant.connections = [{**LISTED[0], "displayName": "renamed"}, LISTED[1]]
    code, _, err = drive(["connection", "add", LISTED[0]["id"]], tenant, capsys)
    assert code == 0, err
    now = json.loads(path.read_text())
    assert {k: json.dumps(now[k]) for k in kept} == {k: json.dumps(v) for k, v in kept.items()}
    assert now["connection"]["displayName"] == "renamed" and now["observed_utc"] >= record["observed_utc"]
    assert {k: now[k] for k in ("connection_id", "data_source", "tenant_id")} == {k: record[k] for k in ("connection_id", "data_source", "tenant_id")}
    assert set(now) == set(record) and catalog_mapping.mapping(catalog_root)[crm]["connections"] == {TENANT: [LISTED[0]["id"]]}


def test_a_recorded_data_source_that_is_not_a_plain_folder_name_is_refused(catalog_root, tenant, capsys):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    erp = datasource_cmd.run("new", None, "ERP", "relational", None, None, None, None)["data_source"]
    tenant.connections = LISTED
    _add(tenant, capsys, LISTED[0]["id"], crm)
    path = _home(catalog_root, LISTED[0]["id"]) / connection.RECORD_FILE
    record = json.loads(path.read_text())
    catalog_mapping.write_mapping(catalog_root, {})
    for given in (f"{crm}/../{erp}", f"../data-sources/{erp}", "..", "."):
        path.write_text(json.dumps({**record, "data_source": given}))
        code, _, err = drive(["connection", "add", LISTED[0]["id"]], tenant, capsys)
        assert code == 2 and f"recorded in {path} for data source {given!r}, which is not a data source folder of this catalog" in err
    assert catalog_mapping.mapping(catalog_root) == {}


def test_add_never_writes_a_mapping_the_connections_record_contradicts(catalog_root, tenant, capsys):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    datasource_cmd.run("new", None, "ERP", "relational", None, None, None, None)
    tenant.connections = LISTED
    _add(tenant, capsys, LISTED[0]["id"], crm)
    catalog_mapping.write_mapping(catalog_root, {})
    code, _, err = drive(["connection", "add", LISTED[1]["id"], "--data-source", crm], tenant, capsys)
    assert code == 2 and f"data source {crm} is not in mapping.json" in err
    code, _, err = drive(["connection", "add", LISTED[1]["id"]], tenant, capsys)
    assert code == 2 and "needs --data-source" in err
    path = _home(catalog_root, LISTED[0]["id"]) / connection.RECORD_FILE
    record = json.loads(path.read_text())
    path.write_text(json.dumps({**record, "tenant_id": "another-tenant"}))
    code, _, err = drive(["connection", "add", LISTED[0]["id"], "--data-source", crm], tenant, capsys)
    assert code == 2 and f"under tenant another-tenant, not the saved tenant {TENANT}" in err
    path.write_text(json.dumps(record))
    shutil.rmtree(catalog_root / catalog_layout.DATA_SOURCES_DIR / crm)
    code, _, err = drive(["connection", "add", LISTED[0]["id"], "--data-source", "ERP"], tenant, capsys)
    assert code == 2 and f"for data source {crm}, which the catalog no longer holds" in err
    assert catalog_mapping.mapping(catalog_root) == {} and json.loads(path.read_text()) == record


def test_probe_and_discover_refuse_a_connection_whose_data_source_no_requirement_names(catalog_root, tenant, capsys):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    tenant.connections = LISTED
    code, _, err = drive(["connection", "add", LISTED[0]["id"], "--data-source", crm], tenant, capsys)
    assert code == 0, err
    for action in ("probe", "discover"):
        code, _, err = drive(["connection", action, LISTED[0]["id"], "--workspace", WS], tenant, capsys)
        assert code == 2 and "no requirement names this connection's data source" in err and "requirement set" in err
    assert _tools(tenant) == ["read_connections"]


def test_a_connection_holds_its_yes_on_the_one_requirement_naming_its_data_source(catalog_root, tenant, capsys):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    tenant.connections = LISTED
    _add(tenant, capsys, LISTED[0]["id"], crm)
    [home] = requirement.naming(catalog_root, crm)
    args = cli_parser.build().parse_args(["connection", "probe", LISTED[0]["id"]])
    tenant_work.connection_work(catalog_root, LISTED[0]["id"], args, home).run.authorization.record(WS)
    stored = json.loads((_home(catalog_root, LISTED[0]["id"]) / connection.RECORD_FILE).read_text())
    assert requirement.authorized(home, WS) and "authorized_workspace" not in stored
    requirement.create(catalog_root, "Other", [crm])
    code, _, err = drive(["connection", "probe", LISTED[0]["id"], "--workspace", WS], tenant, capsys)
    assert code == 2 and "several requirements name" in err and all(h.name in err for h in requirement.naming(catalog_root, crm))


def test_a_workspace_name_is_resolved_and_recorded_on_the_requirement(catalog_root, tenant, capsys):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    tenant.connections = LISTED
    _add(tenant, capsys, LISTED[0]["id"], crm)
    [home] = requirement.naming(catalog_root, crm)
    tenant.workspaces = [{"id": WS, "name": "Sales"}, {"id": OTHER_CONNECTION, "name": "Twin"}, {"id": REPLACED, "name": "twin"}]
    args = cli_parser.build().parse_args(["connection", "probe", LISTED[0]["id"], "--workspace", "sales"])
    with serving(tenant):
        assert workspaces.resolve("sales", home, args) == WS
        assert requirement.workspace(home) == {"name": "Sales", "id": WS}
        tenant.calls.clear()
        assert workspaces.resolve("SALES", home, args) == WS and tenant.calls == []
        with pytest.raises(ProjectError, match="several workspaces are named Twin"):
            workspaces.resolve("Twin", home, args)


def test_a_missing_workspace_is_created_only_with_the_users_yes_on_one_active_capacity(catalog_root, tenant, capsys):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    tenant.connections = LISTED
    _add(tenant, capsys, LISTED[0]["id"], crm)
    [home] = requirement.naming(catalog_root, crm)
    words = ["connection", "probe", LISTED[0]["id"], "--workspace", "New"]
    with serving(tenant):
        with pytest.raises(NeedsUser, match="no active capacity"):
            workspaces.resolve("New", home, cli_parser.build().parse_args(words))
        tenant.capacities = [{"id": WS, "name": "Trial", "state": "Active"}, {"id": REPLACED, "name": "Old", "state": "Suspended"}]
        with pytest.raises(NeedsUser, match=f"about to create it on capacity {WS}"):
            workspaces.resolve("New", home, cli_parser.build().parse_args(words))
        assert tenant.workspaces == []
        made = workspaces.resolve("New", home, cli_parser.build().parse_args([*words, "--authorized-by-user"]))
        assert tenant.workspaces == [{"id": made, "name": "New", "capacity": WS}] and requirement.authorized(home, made)
        tenant.capacities.append({"id": OTHER_CONNECTION, "name": "Second", "state": "Active"})
        with pytest.raises(NeedsUser, match="several capacities are active"):
            workspaces.resolve("Newer", home, cli_parser.build().parse_args(["connection", "probe", LISTED[0]["id"], "--workspace", "Newer"]))


def test_cli_parses_connection_commands_and_keeps_them_out_of_the_guide():
    args = cli_parser.build().parse_args(["connection", "add", "abc", "--data-source", "CRM"])
    assert (args.action, args.id, args.data_source) == ("add", "abc", "CRM")
    assert cli_parser.build().parse_args(["connection"]).action is None
    assert "spotultra connection " not in cli_reference.text() and "`spotultra connections" in cli_reference.text()


def test_connection_params_fill_a_template_from_the_connection_path():
    from spotultra.core import library
    from spotultra.errors import ConfigError

    assert library.connection_params("sql", "server.database.windows.net,1433;CRM") == {"Server": "server.database.windows.net,1433", "Database": "CRM"}
    assert library.connection_params("adls-parquet", "https://lake.dfs.core.windows.net/silver/crm") == {
        "SourceUrl": "https://lake.dfs.core.windows.net/silver/crm"
    }
    with pytest.raises(ConfigError, match="does not have the shape"):
        library.connection_params("sql", "no-database-here")
    with pytest.raises(ConfigError, match="pass --param"):
        library.connection_params("databricks", "anything")


def _answers(listing):
    answered = {
        f"EVALUATE '{library.probe()['table']}'": listing,
        f"EVALUATE '{models.TABLES}'": [{"Name": "T", "Schema": "dbo", "Item": "T"}],
        f"EVALUATE '{models.SCHEMA}'": [{"Item": 0, "Name": "Id", "Position": 0, "TypeName": "Text.Type"}],
        f"EVALUATE '{models.ROWS}'": [{"Item": 0, "Rows": 2}],
    }
    return lambda query: answered.get(query, [])


def test_discover_through_a_connection_profiles_into_its_folder(catalog_root, tenant, capsys):
    datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    tenant.connections = LISTED
    _add(tenant, capsys, LISTED[0]["id"], "crm")
    code, _, err = drive(["connection", "discover", LISTED[1]["id"], "--template", "adls-parquet", "--workspace", WS], tenant, capsys)
    assert code == 2 and "not stored in the catalog" in err
    code, _, err = drive(["connection", "discover", LISTED[0]["id"], "--template", "sql"], tenant, capsys)
    assert code == 2 and "is needed and none is given or recorded" in err
    sql = {"type": "Sql", "path": "server.database.windows.net;CRM"}
    tenant.connections = [{**LISTED[0], "connectionDetails": sql}, {**LISTED[0], "id": OTHER_CONNECTION, "displayName": "other", "connectionDetails": sql}]
    tenant.data_sources = [{"datasourceType": "Sql", "connectionDetails": {"server": "server.database.windows.net", "database": "CRM"}}]
    tenant.item_connections = [{"id": "ds", "connectionDetails": {"type": "SQL", "path": "server.database.windows.net;CRM"}}]
    tenant.query = _answers([])
    tenant.calls.clear()
    argv = ["connection", "discover", LISTED[0]["id"], "--template", "sql", "--workspace", WS, "--replace", f"discovery={REPLACED}", "--approved-by-user"]
    code, result, err = drive(argv, tenant, capsys)
    assert code == 0, err
    home = _home(catalog_root, LISTED[0]["id"])
    name = f"Halverson CRM {LISTED[0]['id']} Discovery"
    assert list(tenant.items) == [name] and tenant.items[name] == REPLACED and "-> HF-CRM" in err
    assert tenant.calls[0] == ("deploy_item", {"workspace": WS, "type": "SemanticModel", "item": REPLACED})
    assert tenant.calls[-1] == ("delete_model", {"workspace": WS, "item": REPLACED})
    assert result["workspace"] == WS and result["params"] == {"Server": "server.database.windows.net,1433", "Database": "CRM"}
    assert (
        (home / PROFILE_FILE).read_text().startswith("# Source profile")
        and not (home / MODEL_FILE).exists()
        and (home / WORK_DIR / DISCOVERY_DIR / "model.draft.yaml").is_file()
        and f"model draft: {home / WORK_DIR / DISCOVERY_DIR / 'model.draft.yaml'}," in err
    )
    stored = json.loads((home / connection.RECORD_FILE).read_text())
    assert (
        stored["profile"]["template"] == "sql"
        and stored["profile"]["model_id"] == REPLACED
        and stored["profile"]["tables"] == 1
        and stored["profile"]["workspace"] == WS
        and stored["profile"]["profiled_utc"].endswith("Z")
    )
    assert stored["profile"]["deleted"] is True and result["deleted"] is True
    assert stored["profile"]["definition"] == str(home / WORK_DIR / DISCOVERY_DIR / "SemanticModel") and Path(result["definition"]).is_dir()
    assert pbip.identify(Path(result["definition"])) == ("SemanticModel", name)
    assert (
        stored["connection"] == LISTED[0] and result["profile"] == str(home / PROFILE_FILE) and result["tables"] == 1 and "spotultra catalog" in result["next"]
    )
    assert drive(["connection"], tenant, capsys)[1][0]["profile"] == {
        "profiled_utc": stored["profile"]["profiled_utc"],
        "template": "sql",
        "params": result["params"],
    }
    tenant.calls.clear()
    code, explicit, err = drive(
        ["connection", "discover", LISTED[0]["id"], "--template", "sql", "--param", "Server=s", "--param", "Database=d"], tenant, capsys
    )
    assert code == 0, err
    assert explicit["params"] == {"Server": "s", "Database": "d"} and explicit["workspace"] == WS and tenant.calls[0][1]["workspace"] == WS
    code, _, err = drive(["connection", "discover", LISTED[0]["id"], "--template", "sql", "--workspace", WS, "--param", "Server"], tenant, capsys)
    assert code == 2 and "use NAME=VALUE" in err
    args = cli_parser.build().parse_args(
        ["connection", "discover", LISTED[0]["id"], "--template", "sql", "--workspace", WS, "--param", "Server=s", "--replace", f"discovery={REPLACED}"]
    )
    assert (args.action, args.id, args.template, args.workspace, args.param, args.replace) == (
        "discover",
        LISTED[0]["id"],
        "sql",
        WS,
        ["Server=s"],
        [f"discovery={REPLACED}"],
    )


ROWS = [
    {"kind": "folder", "name": "crm", "path": "https://lake.dfs.core.windows.net/silver/crm", "extension": "", "leaf": False, "depth": 0},
    {"kind": "folder", "name": "Account", "path": "https://lake.dfs.core.windows.net/silver/crm/Account", "extension": "", "leaf": False, "depth": 1},
    {
        "kind": "file",
        "name": "part-0.parquet",
        "path": "https://lake.dfs.core.windows.net/silver/crm/Account/part-0.parquet",
        "extension": "parquet",
        "leaf": True,
        "depth": 2,
    },
    {"kind": "folder", "name": "Lead", "path": "https://lake.dfs.core.windows.net/silver/crm/Lead", "extension": "", "leaf": False, "depth": 1},
    {
        "kind": "file",
        "name": "part-0.parquet",
        "path": "https://lake.dfs.core.windows.net/silver/crm/Lead/part-0.parquet",
        "extension": "parquet",
        "leaf": True,
        "depth": 2,
    },
    {"kind": "folder", "name": "Notes", "path": "https://lake.dfs.core.windows.net/silver/crm/Notes", "extension": "", "leaf": False, "depth": 1},
    {
        "kind": "folder",
        "name": "_delta_log",
        "path": "https://lake.dfs.core.windows.net/silver/crm/Notes/_delta_log",
        "extension": "",
        "leaf": False,
        "depth": 2,
    },
    {
        "kind": "file",
        "name": "00000.json",
        "path": "https://lake.dfs.core.windows.net/silver/crm/Notes/_delta_log/00000.json",
        "extension": "json",
        "leaf": True,
        "depth": 3,
    },
]


def test_probe_summary_infers_formats_and_picks_the_template():
    from spotultra.core.discovery import probe

    summary = probe.summarize(ROWS, conf=library.probe())
    assert summary["entries"] == 8 and summary["formats"] == {"parquet": 2, "delta": 1} and summary["format"] == "parquet" and summary["mixed"] is True
    assert [d["name"] for d in summary["datasets"]] == ["Account", "Lead", "Notes"]
    chosen, reason = probe.choose_template("AzureDataLakeStorage", summary, templates=library.sources())
    assert chosen == "adls-parquet" and "other formats present too, so pass --template to read one of those instead:\ndelta" in reason
    tables = probe.summarize(
        [
            {"kind": "Table", "name": "Account", "path": "/dbo/Account", "extension": "", "leaf": True, "depth": 1},
            {"kind": "View", "name": "v", "path": "/dbo/v", "extension": "", "leaf": True, "depth": 1},
        ],
        conf=library.probe(),
    )
    assert tables["format"] == "table" and probe.choose_template("SQL", tables, templates=library.sources()) == ("sql", "table found: template sql")
    assert (
        probe.choose_template("Oracle", tables, templates=library.sources())[0] is None
        and "no source template binds" in probe.choose_template("Oracle", tables, templates=library.sources())[1]
    )
    assert (
        probe.choose_template("SQL", probe.summarize([], conf=library.probe()), templates=library.sources())[0] is None
        and "pass --template" in probe.choose_template("SQL", probe.summarize([], conf=library.probe()), templates=library.sources())[1]
    )
    model = probe.model("x Probe", {"Source": "Sql.Database(Server, Database)", "Server": '"s" meta [IsParameterQuery=true]'}, conf=library.probe())
    assert (
        [t.name for t in model.tables] == ["_Contents"]
        and 'Walk(Source, 0, "")' in model.tables[0].m
        and "records = Table.ToRecords(t)," in model.tables[0].m
        and "MaxDepth" not in model.tables[0].m
        and "@Walk(r[Data], depth + 1," in model.tables[0].m
        and "@Walk(r[Content], depth + 1," in model.tables[0].m
        and model.expressions["Source"] == "Sql.Database(Server, Database)"
    )


def test_probe_lists_what_a_connection_sees_and_discover_uses_its_template(catalog_root, tenant, capsys):
    datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)
    tenant.connections = LISTED
    _add(tenant, capsys, LISTED[1]["id"], "crm")
    code, _, err = drive(["connection", "probe", LISTED[1]["id"]], tenant, capsys)
    assert code == 2 and "is needed and none is given or recorded" in err
    tenant.data_sources = [{"datasourceType": "AzureDataLakeStorage", "connectionDetails": {"server": "lake.dfs.core.windows.net", "path": "/silver/crm"}}]
    tenant.item_connections = [{"id": "ds", "connectionDetails": {"type": "AzureDataLakeStorage", "path": "https://lake.dfs.core.windows.net/silver/crm/"}}]
    account = ROWS[1]["path"]
    siblings = [{"kind": "file", "name": f"{i}.bin", "path": f"{account}/{i}.bin", "extension": "bin", "leaf": True, "depth": 2} for i in range(500)]
    listing = [*ROWS[:2], *siblings, *ROWS[2:]]
    tenant.query = _answers(listing)
    tenant.calls.clear()
    code, result, err = drive(["connection", "probe", LISTED[1]["id"], "--workspace", WS], tenant, capsys)
    assert code == 0, err
    rounds = ["deploy_item", "read_data_sources", "read_connections", "bind_connections", "refresh_model", "run_queries", "delete_model"]
    assert _tools(tenant) == rounds
    home = _home(catalog_root, LISTED[1]["id"])
    probe_name = f"Halverson CRM {LISTED[1]['id']} Probe"
    assert list(tenant.items) == [probe_name] and tenant.calls[0][1]["workspace"] == WS and "-> crm lake" in err
    assert tenant.calls[-1] == ("delete_model", {"workspace": WS, "item": tenant.items[probe_name]})
    assert result["probe"]["template"] == "adls-parquet" and result["probe"]["format"] == "parquet" and result["probe"]["datasets"] == 3
    assert [d["name"] for d in result["datasets"]] == ["Account", "Lead", "Notes"]
    assert f"`spotultra connection discover {LISTED[1]['id']} --workspace {WS}`" in result["next"]
    contents = json.loads((home / WORK_DIR / PROBE_DIR / "contents.json").read_text())
    assert contents["rows"] == listing and contents["template"] == "adls-parquet" and contents["formats"] == {"parquet": 2, "delta": 1}
    stored = json.loads((home / connection.RECORD_FILE).read_text())
    assert stored["probe"]["template"] == "adls-parquet" and stored["probe"]["probed_utc"].endswith("Z") and stored["probe"]["workspace"] == WS
    listed = drive(["connection"], tenant, capsys)[1][0]["probe"]
    assert listed["format"] == "parquet" and listed["reason"].startswith("parquet found: template adls-parquet")
    from spotultra.commands.sources.connection import summaries

    assert summaries.profile_choice(catalog_root, LISTED[1]["id"]) == {"template": "adls-parquet", "reason": listed["reason"]}

    tenant.calls.clear()
    code, outcome, err = drive(["connection", "discover", LISTED[1]["id"]], tenant, capsys)
    assert code == 0, err
    assert outcome["template"] == "adls-parquet" and outcome["params"] == {"SourceUrl": LISTED[1]["connectionDetails"]["path"]} and outcome["workspace"] == WS
    assert _tools(tenant).count("deploy_item") == 2 and list(tenant.items)[1:] == [f"Halverson CRM {LISTED[1]['id']} Discovery"]

    datasource_cmd.run("new", None, "Other", "relational", None, None, None, None)["data_source"]
    _add(tenant, capsys, LISTED[0]["id"], "Other")
    tenant.data_sources = []
    tenant.item_connections = []
    tenant.query = _answers([{"kind": "Table", "name": "T", "path": "/dbo/T", "extension": "", "leaf": True, "depth": 1}])
    tenant.calls.clear()
    code, outcome, err = drive(["connection", "discover", LISTED[0]["id"], "--workspace", WS], tenant, capsys)
    assert code == 0, err
    probe_name = f"Other {LISTED[0]['id']} Probe"
    assert probe_name in tenant.items and outcome["template"] == "sql"
    assert _tools(tenant)[:8] == ["read_workspace", *rounds] and _tools(tenant)[-1] == "delete_model"
    args = cli_parser.build().parse_args(["connection", "probe", LISTED[0]["id"], "--workspace", WS])
    assert (args.action, args.id, args.workspace, args.template) == ("probe", LISTED[0]["id"], WS, None)


def _as_m(tenant, capsys, given, connection_id=OTHER_CONNECTION):
    datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)
    tenant.connections = [
        {"id": connection_id, "displayName": "reach", "connectivityType": "ShareableCloud", "connectionDetails": {"type": given["type"], "path": given["path"]}}
    ]
    tenant.data_sources = [given["data_source"]]
    tenant.item_connections = [{"id": "ds", "connectionDetails": {"type": given["type"], "path": given["path"]}}]
    tenant.query = _answers([])
    _add(tenant, capsys, connection_id, "Halverson CRM")
    tenant.calls.clear()


@pytest.mark.parametrize("given", SOURCES_AS_M, ids=[s["type"] for s in SOURCES_AS_M])
def test_discover_with_a_source_file_profiles_the_source_as_written_without_a_probe(catalog_root, tenant, capsys, tmp_path, given):
    _as_m(tenant, capsys, given)
    file = tmp_path / "source.yaml"
    file.write_text(given["text"])
    code, result, err = drive(["connection", "discover", OTHER_CONNECTION, "--workspace", WS, "--source-file", str(file)], tenant, capsys)
    assert code == 0, err
    home = _home(catalog_root, OTHER_CONNECTION)
    name = f"Halverson CRM {OTHER_CONNECTION} Discovery"
    assert list(tenant.items) == [name] and _tools(tenant).count("deploy_item") == 2 and not (home / WORK_DIR / PROBE_DIR).exists()
    assert "-> reach" in err and _tools(tenant)[-1] == "delete_model"
    assert given["source_m"] in (published_tree(Path(result["definition"]), tmp_path / "tree") / "definition" / "expressions.tmdl").read_text()
    written = {**yaml.safe_load(given["text"]), "params": given["params"]}
    stored = json.loads((home / connection.RECORD_FILE).read_text())["profile"]
    assert stored["source"] == written and stored["source_file"] == str(file.resolve()) and "template" not in stored and "params" not in stored
    assert result["source"] == written and result["source_file"] == str(file.resolve()) and "template" not in result and result["tables"] == 1
    assert drive(["connection"], tenant, capsys)[1][0]["profile"] == {"profiled_utc": stored["profiled_utc"], "source_file": str(file.resolve())}

    key, value = given["override"]
    code, again, err = drive(["connection", "discover", OTHER_CONNECTION, "--source-file", str(file), "--param", f"{key}={value}"], tenant, capsys)
    assert code == 0, err
    assert again["source"]["params"] == {**given["params"], key: value} and again["workspace"] == WS


@pytest.mark.parametrize("given", SOURCES_AS_M, ids=[s["type"] for s in SOURCES_AS_M])
def test_a_source_file_that_cannot_be_read_or_is_no_mapping_is_refused(catalog_root, tenant, capsys, tmp_path, given):
    _as_m(tenant, capsys, given)
    listed = tmp_path / "list.yaml"
    listed.write_text("- " + given["source_m"] + "\n")
    broken = tmp_path / "broken.yaml"
    broken.write_text(given["text"].replace("params: {", "params: [", 1))
    for file, message in (
        (tmp_path / "missing.yaml", "cannot be read"),
        (listed, "does not hold the source as a project's spotultra.yaml `source` holds it"),
        (broken, "cannot be read"),
    ):
        code, _, err = drive(["connection", "discover", OTHER_CONNECTION, "--workspace", WS, "--source-file", str(file)], tenant, capsys)
        assert code == 2 and message in err and str(file) in err, err
    scalar = tmp_path / "scalar.yaml"
    scalar.write_text(given["text"].replace("params: {", "params: '{", 1).replace("}\nsource_m", "}'\nsource_m", 1))
    code, _, err = drive(["connection", "discover", OTHER_CONNECTION, "--workspace", WS, "--source-file", str(scalar)], tenant, capsys)
    assert code == 2 and "`params` maps each parameter's name to its value" in err
    code, _, err = drive(["connection", "discover", OTHER_CONNECTION, "--workspace", WS, "--template", "sql", "--source-file", str(listed)], tenant, capsys)
    assert code == 2 and "takes --template <source template> or --source-file" in err
    assert tenant.calls == []


@pytest.mark.parametrize("kind", ["OData", "Web"])
def test_probe_of_a_connection_no_template_binds_says_to_write_the_source_as_m(catalog_root, tenant, capsys, kind):
    given = {**SOURCES_AS_M[1], "type": kind}
    _as_m(tenant, capsys, given)
    for argv in (["connection", "probe", OTHER_CONNECTION, "--workspace", WS], ["connection", "discover", OTHER_CONNECTION, "--workspace", WS]):
        code, _, err = drive(argv, tenant, capsys)
        assert code == 2 and f"no shipped source template binds to connection type {kind}" in err
        assert "write the source as M" in err and f"spotultra connection discover {OTHER_CONNECTION} --workspace {WS} --source-file <file>" in err
    assert tenant.calls == [("read_workspace", {"workspace": WS})]


def test_discover_when_the_probe_chose_no_template_says_to_write_the_source_as_m(catalog_root, tenant, capsys):
    _as_m(tenant, capsys, SOURCES_AS_M[0])
    code, result, err = drive(["connection", "probe", OTHER_CONNECTION, "--workspace", WS], tenant, capsys)
    assert code == 0, err
    assert result["probe"]["template"] is None
    assert f"`spotultra connection discover {OTHER_CONNECTION} --workspace {WS} --template <name>`" in result["next"]
    assert f"`spotultra connection discover {OTHER_CONNECTION} --workspace {WS} --source-file <file>`" in result["next"]
    tenant.calls.clear()
    code, _, err = drive(["connection", "discover", OTHER_CONNECTION], tenant, capsys)
    assert code == 2 and "the probe chose no template. Pass --template <name>" in err and "--source-file <file>" in err
    assert "\nthe probe found nothing it recognises" in err
    assert tenant.calls == []


def test_template_connection_record_failure_recovers_without_repeating_remote_writes(catalog_root, tenant, capsys, monkeypatch):
    from spotultra.core import raw
    from spotultra.errors import ProjectError

    datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)
    tenant.connections = LISTED
    cid = LISTED[0]["id"]
    _add(tenant, capsys, cid, "crm")
    sql = {"type": "Sql", "path": "server.database.windows.net;CRM"}
    tenant.connections = [{**LISTED[0], "connectionDetails": sql}]
    tenant.data_sources = [{"datasourceType": "Sql", "connectionDetails": {"server": "server.database.windows.net", "database": "CRM"}}]
    tenant.item_connections = [{"id": "ds", "connectionDetails": {"type": "SQL", "path": sql["path"]}}]
    tenant.query = _answers([])
    home = _home(catalog_root, cid)
    folder = home / WORK_DIR / DISCOVERY_DIR
    paths = [home / PROFILE_FILE, folder / "model.draft.yaml", folder / "profile.json"]
    record = home / connection.RECORD_FILE
    previous = record.read_bytes()
    write = raw.write_json

    def interrupt(path, content):
        if path == record and "profile" in content:
            raise ProjectError("connection publication interrupted")
        write(path, content)

    argv = ["connection", "discover", cid, "--template", "sql", "--workspace", WS, "--replace", f"discovery={REPLACED}", "--approved-by-user"]
    with monkeypatch.context() as mp:
        mp.setattr(raw, "write_json", interrupt)
        code, _, err = drive(argv, tenant, capsys)
    assert code == 2 and "connection publication interrupted" in err
    assert record.read_bytes() == previous and not any(path.exists() for path in paths)
    tenant.calls.clear()
    code, result, err = drive(argv, tenant, capsys)
    assert code == 0 and result["deleted"] and all(path.is_file() for path in paths), err
    assert not any(tool in {"deploy_item", "refresh_model", "delete_model"} for tool, _ in tenant.calls)


SQL = {"type": "Sql", "path": "server.database.windows.net;CRM"}
IDENTITY = {**LISTED[0], "connectionDetails": SQL, "credentialDetails": {"credentialType": "WorkspaceIdentity", "singleSignOnType": "None"}}
CAPACITY = "00000000-0000-4000-8000-0000000000c1"


def _sql_source(tenant, capsys, listed=IDENTITY):
    datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)
    tenant.connections = [listed]
    _add(tenant, capsys, listed["id"], "crm")
    tenant.data_sources = [{"datasourceType": "Sql", "connectionDetails": {"server": "server.database.windows.net", "database": "CRM"}}]
    tenant.item_connections = [{"id": "ds", "connectionDetails": {"type": "SQL", "path": SQL["path"]}}]
    tenant.query = _answers([{"kind": "Table", "name": "T", "path": "/dbo/T", "extension": "", "leaf": True, "depth": 1}])
    tenant.calls.clear()


def _state_file(catalog_root, connection_id):
    return _home(catalog_root, connection_id) / WORK_DIR / "state.json"


def _state(catalog_root, connection_id):
    path = _state_file(catalog_root, connection_id)
    return json.loads(path.read_text()) if path.is_file() else {}


def test_a_workspace_identity_connection_is_refused_before_anything_is_deployed_in_a_workspace_without_one(catalog_root, tenant, capsys):
    _sql_source(tenant, capsys)
    cid = IDENTITY["id"]
    for argv in (
        ["connection", "discover", cid, "--template", "sql", "--workspace", WS],
        ["connection", "discover", cid, "--workspace", WS],
        ["connection", "probe", cid, "--workspace", WS],
    ):
        tenant.calls.clear()
        code, _, err = drive(argv, tenant, capsys)
        assert code == 2 and "signs in with credential type WorkspaceIdentity" in err and f"workspace Test ({WS}) has no workspace identity" in err, err
        assert f"`spotultra connection remove {cid}`" in err and "nothing was deployed" in err
        assert _tools(tenant) == ["read_workspace"] and tenant.items == {}
    tenant.workspace = {**tenant.workspace, "capacityId": CAPACITY}
    tenant.capacities = [{"id": CAPACITY, "name": "Trial", "sku": "FTL64", "state": "Active"}]
    tenant.calls.clear()
    code, _, err = drive(["connection", "discover", cid, "--workspace", WS], tenant, capsys)
    assert code == 2 and "has no workspace identity" in err and _tools(tenant) == ["read_workspace", "list_capacities"] and tenant.items == {}
    tenant.workspace = {"displayName": "Test", "type": "Workspace", "workspaceIdentity": {"applicationId": "app", "servicePrincipalId": "sp"}}
    tenant.calls.clear()
    code, result, err = drive(["connection", "discover", cid, "--template", "sql", "--workspace", WS], tenant, capsys)
    assert code == 0 and result["deleted"] is True, err
    assert _tools(tenant)[:2] == ["read_workspace", "deploy_item"] and _tools(tenant)[-1] == "delete_model"


def test_other_credentials_need_no_workspace_read(catalog_root, tenant, capsys):
    _sql_source(tenant, capsys, {**IDENTITY, "credentialDetails": {"credentialType": "OAuth2"}})
    code, _, err = drive(["connection", "discover", IDENTITY["id"], "--template", "sql", "--workspace", WS], tenant, capsys)
    assert code == 0 and _tools(tenant)[0] == "deploy_item", err


def test_a_discovery_that_fails_after_deploying_deletes_its_model_and_keeps_the_error(catalog_root, tenant, capsys):
    _sql_source(tenant, capsys, LISTED[0])
    cid = LISTED[0]["id"]
    tenant.refresh_status, tenant.refresh_error = "Failed", "Premium_ASWL_Error: the workspace has no identity"
    code, _, err = drive(["connection", "discover", cid, "--template", "sql", "--workspace", WS], tenant, capsys)
    model = tenant.items[f"Halverson CRM {cid} Discovery"]
    assert code == 2 and "refresh Failed: Premium_ASWL_Error: the workspace has no identity" in err, err
    assert f"The temporary discovery model {model} this run deployed was deleted from workspace {WS}" in err
    assert tenant.calls[-1] == ("delete_model", {"workspace": WS, "item": model}) and not _state(catalog_root, cid)["discovery"].get("item_id")
    tenant.calls.clear()
    code, _, err = drive(["connection", "probe", cid, "--workspace", WS], tenant, capsys)
    probe = tenant.items[f"Halverson CRM {cid} Probe"]
    assert code == 2 and "refresh Failed" in err and f"The temporary probe model {probe} this run deployed was deleted" in err
    assert tenant.calls[-1] == ("delete_model", {"workspace": WS, "item": probe}) and not _state(catalog_root, cid)["probe"].get("item_id")


def test_a_failed_discovery_whose_model_cannot_be_deleted_says_it_was_left_and_a_rerun_cleans_it_up(catalog_root, tenant, capsys):
    _sql_source(tenant, capsys, LISTED[0])
    cid = LISTED[0]["id"]
    tenant.refresh_status, tenant.refresh_error = "Failed", "Premium_ASWL_Error"
    tenant.failures["delete_model"] = {"code": "forbidden", "message": "no delete permission"}
    argv = ["connection", "discover", cid, "--template", "sql", "--workspace", WS]
    code, _, err = drive(argv, tenant, capsys)
    model = tenant.items[f"Halverson CRM {cid} Discovery"]
    assert code == 2 and "refresh Failed: Premium_ASWL_Error" in err
    assert f"The temporary discovery model {model} this run deployed is still in workspace {WS}: deleting it failed (no delete permission)" in err
    assert f"`spotultra connection remove {cid}`" in err and _state(catalog_root, cid)["discovery"]["item_id"] == model
    tenant.refresh_status, tenant.refresh_error = "Completed", None
    del tenant.failures["delete_model"]
    tenant.calls.clear()
    code, result, err = drive(argv, tenant, capsys)
    assert code == 0 and result["deleted"] is True, err
    assert tenant.calls[0] == ("deploy_item", {"workspace": WS, "type": "SemanticModel", "item": model})
    assert tenant.calls[-1] == ("delete_model", {"workspace": WS, "item": model}) and not _state(catalog_root, cid)["discovery"].get("item_id")


def test_remove_deletes_the_recorded_temporary_models_then_unrecords_the_connection(catalog_root, tenant, capsys):
    _sql_source(tenant, capsys, LISTED[0])
    cid = LISTED[0]["id"]
    [source] = list(catalog_mapping.mapping(catalog_root))
    tenant.refresh_status, tenant.refresh_error = "Failed", "Premium_ASWL_Error"
    tenant.failures["delete_model"] = {"code": "forbidden", "message": "no delete permission"}
    assert drive(["connection", "discover", cid, "--template", "sql", "--workspace", WS], tenant, capsys)[0] == 2
    model = _state(catalog_root, cid)["discovery"]["item_id"]
    _state_file(catalog_root, cid).write_text(json.dumps({**_state(catalog_root, cid), "profiling_pipeline": {"item_id": "pipe", "workspace_id": WS}}))
    code, _, err = drive(["connection", "remove", cid], tenant, capsys)
    assert code == 2 and "no delete permission" in err and _home(catalog_root, cid).is_dir()
    assert catalog_mapping.mapping(catalog_root)[source]["connections"] == {TENANT: [cid]}
    del tenant.failures["delete_model"]
    tenant.calls.clear()
    code, result, err = drive(["connection", "remove", cid], tenant, capsys)
    assert code == 0, err
    assert tenant.calls == [("delete_model", {"workspace": WS, "item": model})] and f"temporary discovery model {model} deleted" in err
    assert result["connection"] == cid and result["data_source"] == ["Halverson CRM"] and result["deleted"] == [model]
    assert result["removed"] == str(_home(catalog_root, cid)) and "pipe" in result["left"][0] and "Halverson CRM no longer list" in result["next"]
    assert f"its folder {_home(catalog_root, cid)} is deleted" in result["next"] and "forgotten" not in result
    assert not _home(catalog_root, cid).exists() and catalog_mapping.mapping(catalog_root)[source]["connections"] == {}
    assert drive(["connection"], tenant, capsys)[1] == []
    code, _, err = drive(["connection", "remove", cid], tenant, capsys)
    assert code == 2 and "is neither stored in the catalog nor named in mapping.json" in err


def test_remove_asks_for_authorization_without_a_requirement_and_forgets_a_model_already_gone(catalog_root, tenant, capsys):
    datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)
    tenant.connections = LISTED
    code, _, err = drive(["connection", "add", LISTED[1]["id"], "--data-source", "crm"], tenant, capsys)
    assert code == 0, err
    home = _home(catalog_root, LISTED[1]["id"])
    _state_file(catalog_root, LISTED[1]["id"]).write_text(json.dumps({"probe": {"item_id": REPLACED, "workspace_id": WS}}))
    tenant.calls.clear()
    code, printed, _ = drive(["connection", "remove", LISTED[1]["id"]], tenant, capsys, authorize=False)
    assert "--authorized-by-user" in printed["needs_user"]["then"] and tenant.calls == [] and home.is_dir()
    tenant.failures["delete_model"] = {"code": "item_not_found", "message": "gone"}
    code, result, err = drive(["connection", "remove", LISTED[1]["id"], "--authorized-by-user"], tenant, capsys)
    assert code == 0 and result["deleted"] == [] and result["forgotten"] == [REPLACED] and "left" not in result and not home.exists(), err
    assert f"temporary probe model {REPLACED} was already gone" in err and "deleted from workspace" not in err
    assert tenant.calls == [("delete_model", {"workspace": WS, "item": REPLACED})]


def test_cli_parses_connection_remove():
    args = cli_parser.build().parse_args(["connection", "remove", LISTED[0]["id"], "--authorized-by-user"])
    assert (args.action, args.id, args.authorized_by_user) == ("remove", LISTED[0]["id"], True)


def test_remove_needs_no_authorization_when_the_requirement_already_holds_it_for_the_workspace(catalog_root, tenant, capsys):
    _sql_source(tenant, capsys, LISTED[0])
    cid = LISTED[0]["id"]
    [home] = requirement.naming(catalog_root, json.loads((_home(catalog_root, cid) / connection.RECORD_FILE).read_text())["data_source"])
    requirement.authorize(home, WS)
    _state_file(catalog_root, cid).write_text(json.dumps({"discovery": {"item_id": REPLACED, "workspace_id": WS}}))
    code, result, err = drive(["connection", "remove", cid], tenant, capsys, authorize=False)
    assert code == 0 and isinstance(result, dict) and result["deleted"] == [REPLACED], (result, err)
    assert tenant.calls == [("delete_model", {"workspace": WS, "item": REPLACED})] and not _home(catalog_root, cid).exists()


def test_remove_of_a_connection_only_mapping_json_names_says_only_the_mapping_changed(catalog_root, tenant, capsys):
    _sql_source(tenant, capsys, LISTED[0])
    cid = LISTED[0]["id"]
    shutil.rmtree(_home(catalog_root, cid))
    code, result, err = drive(["connection", "remove", cid], tenant, capsys, authorize=False)
    assert code == 0 and tenant.calls == [] and result["deleted"] == [] and "removed" not in result, err
    assert "it had no folder in the catalog, so only mapping.json changed" in result["next"] and "is deleted" not in result["next"]
    assert all(cid not in ids for entry in catalog_mapping.mapping(catalog_root).values() for ids in entry["connections"].values())


def test_remove_names_what_the_fabric_route_keeps_for_the_connection(catalog_root, tenant, capsys):
    datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)
    tenant.connections = LISTED
    cid = LISTED[1]["id"]
    assert drive(["connection", "add", cid, "--data-source", "crm"], tenant, capsys)[0] == 0
    record = _home(catalog_root, cid) / connection.RECORD_FILE
    record.write_text(json.dumps({**json.loads(record.read_text()), "profile": {"status": "complete", "tables": 3}}))
    kit = catalog_root / catalog_layout.PROFILING_DIR / WORK_DIR / "state.json"
    kit.parent.mkdir(parents=True, exist_ok=True)
    kit.write_text(json.dumps({"profiling_lakehouse": {"item_id": "lake", "workspace_id": WS}}))
    tenant.calls.clear()
    code, result, err = drive(["connection", "remove", cid], tenant, capsys, authorize=False)
    assert code == 0 and tenant.calls == [], err
    stored, shortcut = result["left"]
    assert f"lakehouse lake in workspace {WS}" in stored and f"Files/profiles/AzureDataLakeStorage/{cid}" in stored
    assert f"the shortcut Files/sources/{cid}" in shortcut
