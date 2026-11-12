import json
from pathlib import Path

import pytest

from spotultra import config
from spotultra.cli import parser as cli_parser
from spotultra.cli import reference as cli_reference
from spotultra.commands.requirements import datasource as datasource_cmd
from spotultra.commands.setup import catalog as catalog_cmd
from spotultra.commands.sources import connection as connection_cmd
from spotultra.core import connection
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import mapping as catalog_mapping
from spotultra.errors import ProjectError

TENANT = [
    {
        "id": "11111111-1111-1111-1111-111111111111",
        "displayName": "HF-CRM",
        "connectivityType": "ShareableCloud",
        "connectionDetails": {"type": "SQL", "path": "server.database.windows.net,1433;CRM"},
        "privacyLevel": "Organizational",
    },
    {
        "id": "22222222-2222-2222-2222-222222222222",
        "displayName": "crm lake",
        "connectivityType": "ShareableCloud",
        "connectionDetails": {"type": "AzureDataLakeStorage", "path": "https://lake.dfs.core.windows.net/silver/crm"},
    },
]


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(tmp_path / "dot"))
    monkeypatch.delenv("SPOTULTRA_CATALOG", raising=False)
    location = tmp_path / "projects"
    location.mkdir()
    with config.scope({"tenant": {"id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"}}):
        created = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
        monkeypatch.chdir(created)
        yield created


def test_add_stores_the_tenant_record_verbatim_and_maps_it_to_the_data_source(root):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    assert connection_cmd.run(None, None, None) == []
    stored = connection_cmd.run("add", TENANT[0]["id"], "crm", fetch=lambda: TENANT)
    home = root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR / TENANT[0]["id"]
    on_disk = json.loads((home / connection.RECORD_FILE).read_text())
    assert on_disk["connection"] == TENANT[0] and on_disk["data_source"] == crm and on_disk["tenant_id"] and on_disk["observed_utc"].endswith("Z")
    assert stored["connection_id"] == TENANT[0]["id"] and "Halverson CRM now has this connection" in stored["next"]
    assert catalog_mapping.mapping(root)[crm]["connections"] == {on_disk["tenant_id"]: [TENANT[0]["id"]]}
    connection_cmd.run("add", TENANT[1]["id"], crm, fetch=lambda: TENANT)
    assert catalog_mapping.mapping(root)[crm]["connections"] == {on_disk["tenant_id"]: [TENANT[0]["id"], TENANT[1]["id"]]}
    listed = connection_cmd.run(None, None, None)
    assert [c["connection"] for c in listed] == sorted(c["id"] for c in TENANT)
    assert listed[0] == {
        "connection": TENANT[0]["id"],
        "name": "HF-CRM",
        "type": "SQL",
        "path": TENANT[0]["connectionDetails"]["path"],
        "data_source": "Halverson CRM",
        "observed_utc": on_disk["observed_utc"],
        "templates": {"sql": ["Server", "Database"]},
        "probe": None,
        "profile": False,
    }
    assert datasource_cmd.run(None, None, None, None, None, None, None, None)[0]["connections"] == 2
    again = connection_cmd.run("add", TENANT[0]["id"], "Halverson CRM", fetch=lambda: TENANT)
    assert again["observed_utc"] >= on_disk["observed_utc"] and catalog_mapping.mapping(root)[crm]["connections"] == {
        on_disk["tenant_id"]: [TENANT[0]["id"], TENANT[1]["id"]]
    }
    assert catalog_cmd.status(str(root))["counts"][f"{catalog_layout.DATA_SOURCES_DIR}/{catalog_layout.CONNECTIONS_DIR}"] == 2


def test_add_refuses_unknown_connections_missing_arguments_and_a_second_data_source(root):
    datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)
    erp = datasource_cmd.run("new", None, "ERP", "relational", None, None, None, None)["data_source"]
    with pytest.raises(ProjectError, match="needs the connection id"):
        connection_cmd.run("add", None, "Halverson CRM", fetch=lambda: TENANT)
    with pytest.raises(ProjectError, match="needs --data-source"):
        connection_cmd.run("add", TENANT[0]["id"], None, fetch=lambda: TENANT)
    with pytest.raises(ProjectError, match="no data source is called 'MES'"):
        connection_cmd.run("add", TENANT[0]["id"], "MES", fetch=lambda: TENANT)
    with pytest.raises(
        ProjectError, match=r"no connection 99999999-9999-9999-9999-999999999999 is visible to this sign-in; visible: HF-CRM \(11111111…\), crm lake"
    ):
        connection_cmd.run("add", "99999999-9999-9999-9999-999999999999", "Halverson CRM", fetch=lambda: TENANT)
    connection_cmd.run("add", TENANT[0]["id"], "Halverson CRM", fetch=lambda: TENANT)
    with pytest.raises(ProjectError, match="already reaches data source Halverson CRM"):
        connection_cmd.run("add", TENANT[0]["id"], erp, fetch=lambda: TENANT)
    assert catalog_mapping.mapping(root)[erp]["connections"] == {}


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


def test_discover_through_a_connection_profiles_into_its_folder(root):
    from spotultra.core.project import DISCOVERY_DIR, MODEL_FILE, PROFILE_FILE

    datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    connection_cmd.run("add", TENANT[0]["id"], "crm", fetch=lambda: TENANT)
    with pytest.raises(ProjectError, match="not stored in the catalog"):
        connection_cmd.discover(root, TENANT[1]["id"], "adls-parquet", "WS", [], False)
    seen = {}

    def fake_discover(project, log, replace):
        seen.update(project=project, replace=replace)
        project.path(PROFILE_FILE).write_text("# Source profile\n")
        project.path(MODEL_FILE).write_text("tables: []\n")
        (project.path(DISCOVERY_DIR) / f"{project.name} Discovery.SemanticModel" / "definition").mkdir(parents=True, exist_ok=True)
        log("profiled 3 tables")
        return {"model_id": "m-1", "tables": 3, "joins": 1}

    removed = []

    def fake_remove(workspace, model_id):
        removed.append((workspace, model_id))
        return True

    defaulted = connection_cmd.discover(root, TENANT[0]["id"], "sql", None, [], False, log=lambda line: None, runner=fake_discover, remover=fake_remove)
    assert seen["project"].workspace == "My Workspace" and defaulted["workspace"] == "My Workspace"
    result = connection_cmd.discover(root, TENANT[0]["id"], "sql", "WS", [], True, log=lambda line: None, runner=fake_discover, remover=fake_remove)
    home = root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR / TENANT[0]["id"]
    project = seen["project"]
    assert (
        project.dir == home
        and project.name == f"Halverson CRM {TENANT[0]['id'][:8]}"
        and project.workspace == "WS"
        and project.connection == "HF-CRM"
        and seen["replace"] is True
    )
    assert project.source == {"template": "sql", "params": {"Server": "server.database.windows.net,1433", "Database": "CRM"}}
    assert (
        (home / PROFILE_FILE).read_text() == "# Source profile\n" and not (home / MODEL_FILE).exists() and (home / DISCOVERY_DIR / "model.draft.yaml").is_file()
    )
    stored = json.loads((home / connection.RECORD_FILE).read_text())
    assert (
        stored["profile"]["template"] == "sql"
        and stored["profile"]["model_id"] == "m-1"
        and stored["profile"]["tables"] == 3
        and stored["profile"]["profiled_utc"].endswith("Z")
    )
    assert removed == [("My Workspace", "m-1"), ("WS", "m-1")] and stored["profile"]["deleted"] is True and result["deleted"] is True
    assert stored["profile"]["definition"] == str(home / DISCOVERY_DIR / f"{project.name} Discovery.SemanticModel") and Path(result["definition"]).is_dir()
    assert (
        stored["connection"] == TENANT[0] and result["profile"] == str(home / PROFILE_FILE) and result["tables"] == 3 and "spotultra catalog" in result["next"]
    )
    assert connection_cmd.run(None, None, None)[0]["profile"] is True
    explicit = connection_cmd.discover(
        root, TENANT[0]["id"], "sql", "WS", ["Server=s", "Database=d"], False, log=lambda line: None, runner=fake_discover, remover=fake_remove
    )
    assert explicit["params"] == {"Server": "s", "Database": "d"}
    with pytest.raises(ProjectError, match="use NAME=VALUE"):
        connection_cmd.discover(root, TENANT[0]["id"], "sql", "WS", ["Server"], False, log=lambda line: None, runner=fake_discover, remover=fake_remove)
    args = cli_parser.build().parse_args(
        ["connection", "discover", TENANT[0]["id"], "--template", "sql", "--workspace", "WS", "--param", "Server=s", "--replace"]
    )
    assert (args.action, args.id, args.template, args.workspace, args.param, args.replace) == ("discover", TENANT[0]["id"], "sql", "WS", ["Server=s"], True)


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

    summary = probe.summarize(ROWS)
    assert summary["entries"] == 8 and summary["formats"] == {"parquet": 2, "delta": 1} and summary["format"] == "parquet" and summary["mixed"] is True
    assert [d["name"] for d in summary["datasets"]] == ["Account", "Lead", "Notes"]
    chosen, reason = probe.choose_template("AzureDataLakeStorage", summary)
    assert chosen == "adls-parquet" and "other formats present too (delta)" in reason
    tables = probe.summarize(
        [
            {"kind": "Table", "name": "Account", "path": "/dbo/Account", "extension": "", "leaf": True, "depth": 1},
            {"kind": "View", "name": "v", "path": "/dbo/v", "extension": "", "leaf": True, "depth": 1},
        ]
    )
    assert tables["format"] == "table" and probe.choose_template("SQL", tables) == ("sql", "table found: template sql")
    assert probe.choose_template("Oracle", tables)[0] is None and "no source template binds" in probe.choose_template("Oracle", tables)[1]
    assert probe.choose_template("SQL", probe.summarize([]))[0] is None and "pass --template" in probe.choose_template("SQL", probe.summarize([]))[1]
    model = probe.model("x Probe", {"Source": "Sql.Database(Server, Database)", "Server": '"s" meta [IsParameterQuery=true]'})
    assert (
        [t.name for t in model.tables] == ["_Contents"]
        and 'Walk(Source, 0, "")' in model.tables[0].m
        and model.expressions["Source"] == "Sql.Database(Server, Database)"
    )


def test_probe_lists_what_a_connection_sees_and_discover_uses_its_template(root):
    from spotultra.core.project import PROBE_DIR, PROFILE_FILE

    datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)
    connection_cmd.run("add", TENANT[1]["id"], "crm", fetch=lambda: TENANT)
    seen = {}

    def fake_probe(project, model, replace, say):
        seen.update(project=project, model=model)
        say("probing")
        return ROWS

    defaulted = connection_cmd.probe(root, TENANT[1]["id"], None, log=lambda line: None, runner=fake_probe)
    assert seen["project"].workspace == "My Workspace" and defaulted["workspace"] == "My Workspace" and "--workspace 'My Workspace'" in defaulted["next"]
    result = connection_cmd.probe(root, TENANT[1]["id"], "Finance Sandbox", log=lambda line: None, runner=fake_probe)
    home = root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR / TENANT[1]["id"]
    assert (
        seen["project"].dir == home
        and seen["project"].source["params"] == {"SourceUrl": TENANT[1]["connectionDetails"]["path"]}
        and seen["model"].name.endswith("Probe")
    )
    assert result["probe"]["template"] == "adls-parquet" and result["probe"]["format"] == "parquet" and result["probe"]["datasets"] == 3
    assert [d["name"] for d in result["datasets"]] == ["Account", "Lead", "Notes"]
    assert f"`spotultra connection discover {TENANT[1]['id']} --workspace 'Finance Sandbox'`" in result["next"]
    contents = json.loads((home / PROBE_DIR / connection_cmd.CONTENTS_FILE).read_text())
    assert contents["rows"] == ROWS and contents["template"] == "adls-parquet" and contents["formats"] == {"parquet": 2, "delta": 1}
    stored = json.loads((home / connection.RECORD_FILE).read_text())
    assert stored["probe"]["template"] == "adls-parquet" and stored["probe"]["probed_utc"].endswith("Z")
    assert connection_cmd.run(None, None, None)[0]["probe"]["format"] == "parquet"

    def fake_discover(project, log, replace):
        seen["discover"] = project
        project.path(PROFILE_FILE).write_text("# Source profile\n")
        return {"model_id": "m-2", "tables": 3, "joins": 0}

    outcome = connection_cmd.discover(root, TENANT[1]["id"], None, "WS", [], False, log=lambda line: None, runner=fake_discover, remover=lambda w, m: True)
    assert outcome["template"] == "adls-parquet" and seen["discover"].source == {
        "template": "adls-parquet",
        "params": {"SourceUrl": TENANT[1]["connectionDetails"]["path"]},
    }

    datasource_cmd.run("new", None, "Other", "relational", None, None, None, None)["data_source"]
    connection_cmd.run("add", TENANT[0]["id"], "Other", fetch=lambda: TENANT)
    probed = []
    outcome = connection_cmd.discover(
        root,
        TENANT[0]["id"],
        None,
        "WS",
        [],
        False,
        log=lambda line: None,
        runner=fake_discover,
        remover=lambda w, m: True,
        prober=lambda project, model, replace, say: (
            probed.append(project.name) or [{"kind": "Table", "name": "T", "path": "/dbo/T", "extension": "", "leaf": True, "depth": 1}]
        ),
    )
    assert probed and outcome["template"] == "sql"
    args = cli_parser.build().parse_args(["connection", "probe", TENANT[0]["id"], "--workspace", "WS"])
    assert (args.action, args.id, args.workspace, args.template) == ("probe", TENANT[0]["id"], "WS", None)


def test_my_workspace_resolves_to_the_personal_workspace_and_urls_name_the_tenant(monkeypatch):
    import types

    from spotultra.service import fabric, powerbi

    listed = [
        {"id": "11111111-aaaa-4aaa-8aaa-111111111111", "displayName": "Sales", "type": "Workspace"},
        {"id": "22222222-bbbb-4bbb-8bbb-222222222222", "displayName": "My workspace", "type": "Personal"},
    ]
    monkeypatch.setattr(fabric, "request", lambda *a, **k: types.SimpleNamespace(ok=lambda what: {"value": listed}))
    monkeypatch.setattr(fabric, "_personal", {})
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "ccfac547-6109-4c03-9bea-9a1c7eafcfb9")
    assert (
        fabric.workspace_id("My Workspace") == listed[1]["id"]
        and fabric.workspace_id("me") == listed[1]["id"]
        and fabric.workspace_id("Sales") == listed[0]["id"]
    )
    assert fabric.is_personal(listed[1]["id"]) and not fabric.is_personal(listed[0]["id"])
    assert powerbi.workspace_url(listed[1]["id"]) == "https://app.powerbi.com/groups/me/list?ctid=ccfac547-6109-4c03-9bea-9a1c7eafcfb9"
    assert powerbi.workspace_url(listed[0]["id"]) == f"https://app.powerbi.com/groups/{listed[0]['id']}/list?ctid=ccfac547-6109-4c03-9bea-9a1c7eafcfb9"
    assert powerbi.report_url(listed[0]["id"], "r1") == f"https://app.powerbi.com/groups/{listed[0]['id']}/reports/r1?ctid=ccfac547-6109-4c03-9bea-9a1c7eafcfb9"
    assert powerbi._scope(listed[1]["id"]) == "" and powerbi._scope(listed[0]["id"]) == f"/groups/{listed[0]['id']}"
    monkeypatch.setattr(fabric, "request", lambda *a, **k: types.SimpleNamespace(ok=lambda what: {"value": listed[:1]}))
    monkeypatch.setattr(fabric, "_personal", {})
    with pytest.raises(Exception, match="no personal workspace"):
        fabric.workspace_id("My Workspace")
