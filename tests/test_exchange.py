import json
from pathlib import Path

import pytest
from catalog_test_support import MODEL_PROJECT, WORKSPACE, install_data_folder, make_project
from exchange_test_support import Tenant, drive, serving

from spotultra.cli import app
from spotultra.commands.shared import state
from spotultra.commands.shared.session import opening
from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import roots as catalog_roots
from spotultra.errors import ProjectError
from spotultra.exchange import instructions
from spotultra.exchange import layout as exchange_layout


def _pause(argv: list[str], capsys) -> dict:
    app.main([*argv, "--json"])
    return json.loads(capsys.readouterr().out)


def test_a_command_that_needs_the_tenant_asks_for_authorization_first(project_dir, capsys):
    paused = _pause(["model", "deploy", "-p", str(project_dir)], capsys)["needs_user"]
    assert paused["workspace"] == WORKSPACE and paused["subject"]["project"] == MODEL_PROJECT
    assert paused["then"][-1] == "--authorized-by-user" and "--run-id" not in paused["then"]
    assert not (project_dir / ".spotultra" / "run").exists()


def _record(project_dir) -> dict:
    return json.loads((opening.open_project(project_dir).work / "run" / "run.json").read_text())


def _interrupt(tenant, tool: str, after: bool):
    call = tenant.call

    def interrupted(name, arguments):
        if name == tool:
            tenant.call = call
            if after:
                call(name, arguments)
            raise KeyboardInterrupt
        return call(name, arguments)

    tenant.call = interrupted


def _deploy(project_dir, tenant, *more: str):
    with serving(tenant):
        app.main(["model", "deploy", "-p", str(project_dir), "--authorized-by-user", *more])


def test_a_command_calls_each_step_itself_and_records_the_item_by_kind(project_dir, tenant, capsys):
    code, printed, _ = drive(["model", "deploy", "-p", str(project_dir), "--no-refresh"], tenant, capsys)
    assert code == 0 and printed["created"] is True
    assert [tool for tool, _ in tenant.calls] == ["deploy_item", "read_data_sources", "read_connections"]
    record = _record(project_dir)
    assert record["finished"] is True and record["run_id"] and all(s["settled"] for s in record["steps"])
    assert state.item(opening.open_project(project_dir), "semantic_model")["item_id"] == printed["id"]


def test_a_run_cut_off_mid_way_resumes_without_sending_a_step_twice(project_dir, tenant, capsys):
    _interrupt(tenant, "read_data_sources", after=False)
    with pytest.raises(KeyboardInterrupt):
        _deploy(project_dir, tenant, "--no-refresh")
    assert _record(project_dir)["finished"] is False
    _deploy(project_dir, tenant, "--no-refresh")
    assert [tool for tool, _ in tenant.calls] == ["deploy_item", "read_data_sources", "read_connections"]
    assert tenant.statuses >= 2 and _record(project_dir)["finished"] is True


def test_a_lost_first_reply_joins_the_same_run_through_its_start_token(project_dir, tenant, capsys):
    _interrupt(tenant, "deploy_item", after=True)
    with pytest.raises(KeyboardInterrupt):
        _deploy(project_dir, tenant, "--no-refresh")
    assert _record(project_dir)["run_id"] is None
    _deploy(project_dir, tenant, "--no-refresh")
    assert [tool for tool, _ in tenant.calls].count("deploy_item") == 1 and _record(project_dir)["run_id"]


def test_local_files_changed_before_a_resumed_run_start_a_new_run(project_dir, tenant, capsys):
    _interrupt(tenant, "read_data_sources", after=False)
    with pytest.raises(KeyboardInterrupt):
        _deploy(project_dir, tenant, "--no-refresh")
    first = _record(project_dir)["run_id"]
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("Amount: decimal", "Amount: {type: decimal, desc: Net amount.}"))
    _deploy(project_dir, tenant, "--no-refresh")
    assert [tool for tool, _ in tenant.calls].count("deploy_item") == 2 and _record(project_dir)["run_id"] != first


def test_a_lost_run_with_no_change_left_unrecorded_starts_again(project_dir, tenant, capsys):
    drive(["model", "deploy", "-p", str(project_dir)], tenant, capsys)
    query = ["query", 'EVALUATE ROW("n", 1)', "-p", str(project_dir)]
    _interrupt(tenant, "run_queries", after=False)
    with pytest.raises(KeyboardInterrupt), serving(tenant):
        app.main(query)
    first = _record(project_dir)["run_id"]
    tenant.runs.clear()
    code, _, _ = drive(query, tenant, capsys)
    assert code == 0 and [tool for tool, _ in tenant.calls].count("run_queries") == 1 and _record(project_dir)["run_id"] != first


@pytest.mark.parametrize("tool", ["read_data_sources", "refresh_model"])
def test_a_lost_run_with_a_change_not_recorded_stops_as_uncertain(project_dir, tenant, capsys, tool):
    _interrupt(tenant, tool, after=True)
    with pytest.raises(KeyboardInterrupt):
        _deploy(project_dir, tenant)
    tenant.runs.clear()
    sent = [name for name, _ in tenant.calls]
    with pytest.raises(SystemExit) as stopped:
        _deploy(project_dir, tenant)
    assert stopped.value.code == 2 and "no longer knows run" in capsys.readouterr().err
    assert [name for name, _ in tenant.calls] == sent and _record(project_dir)["finished"] is True


def test_an_uncertain_change_stops_with_exit_code_2(project_dir, tenant, capsys):
    call = tenant.call
    tenant.call = lambda tool, arguments: {**call(tool, arguments), "status": "uncertain", "error": {"code": "outcome_uncertain", "message": "sent"}}
    with pytest.raises(SystemExit) as stopped:
        _deploy(project_dir, tenant)
    assert stopped.value.code == 2 and "may or may not have made its change" in capsys.readouterr().err


def test_without_a_running_mcp_the_command_says_so(project_dir, capsys):
    with pytest.raises(SystemExit) as stopped:
        app.main(["model", "deploy", "-p", str(project_dir), "--authorized-by-user"])
    assert stopped.value.code == 2 and instructions.text("mcp_not_running", folder=exchange_layout.endpoints_folder()) in capsys.readouterr().err


def test_an_own_item_gone_from_the_tenant_is_forgotten(project_dir, tenant, capsys):
    drive(["model", "deploy", "-p", str(project_dir)], tenant, capsys)
    tenant.failures["deploy_item"] = {"code": "item_not_found", "message": "gone"}
    code, _, err = drive(["model", "deploy", "-p", str(project_dir)], tenant, capsys)
    assert code == 2 and "no longer in the tenant" in err
    assert "item_id" not in state.item(opening.open_project(project_dir), "semantic_model")
    tenant.failures.clear()
    code, printed, _ = drive(["model", "deploy", "-p", str(project_dir)], tenant, capsys)
    assert printed["created"] is True


def test_a_failed_step_reports_and_records_the_services_detail_when_the_server_gives_it(project_dir, tenant, capsys):
    tenant.failures["deploy_item"] = {"code": "operation_failed", "message": "refused"}
    code, _, err = drive(["model", "deploy", "-p", str(project_dir)], tenant, capsys)
    assert code == 2 and "refused" in err and "what the service answered" not in err
    assert all("details" not in step for step in _record(project_dir)["steps"])
    details = {"http_status": 403, "error_code": "InsufficientPermissions", "request_ids": {"x-ms-request-id": "00000000-0000-4000-8000-000000000071"}}
    tenant.failures["deploy_item"] = {"code": "operation_failed", "message": "refused", "details": details}
    code, _, err = drive(["model", "deploy", "-p", str(project_dir)], tenant, capsys)
    assert code == 2 and "refused\nwhat the service answered:\nhttp_status: 403\nerror_code: InsufficientPermissions" in err
    assert 'request_ids: {"x-ms-request-id": "00000000-0000-4000-8000-000000000071"}' in err
    assert [step["details"] for step in _record(project_dir)["steps"] if "details" in step] == [details]


def test_replacing_an_item_the_project_did_not_author_needs_approval(project_dir, tenant, capsys):
    other = "00000000-0000-4000-8000-0000000000dd"
    code, _, err = drive(["model", "deploy", "-p", str(project_dir), "--replace", f"semantic_model={other}"], tenant, capsys)
    assert code == 2 and "did not author" in err
    argv = ["model", "deploy", "-p", str(project_dir), "--replace", f"semantic_model={other}", "--approved-by-user"]
    paused = _pause(argv, capsys)["needs_user"]
    assert paused["then"][-2:] == ["--authorized-by-user", "--approved-by-user"]
    code, printed, _ = drive(argv, tenant, capsys)
    assert code == 0 and printed["id"] == other and printed["created"] is False


def test_the_cli_is_refused_until_it_is_set_up(tmp_path, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(tmp_path / "nowhere"))
    with pytest.raises(ProjectError, match=r"not set up.*spotultra catalog init --data-root"):
        catalog_roots.catalog_root()
    install_data_folder(tmp_path, monkeypatch, catalog=False)
    with pytest.raises(ProjectError, match="has no `catalog` folder"):
        catalog_install.create()
    install_data_folder(tmp_path, monkeypatch)
    with pytest.raises(ProjectError, match="no scaffold yet"):
        catalog_roots.catalog_root()
    assert catalog_install.create()["catalog"] == str(catalog_roots.catalog_root())


def test_the_tenant_is_read_from_the_mcp_data_folder(tmp_path, monkeypatch):
    install_data_folder(tmp_path, monkeypatch, tenant=None)
    with pytest.raises(ProjectError, match="no saved tenant"):
        catalog_roots.tenant()
    assert catalog_roots.tenant(required=False) is None
    install_data_folder(tmp_path, monkeypatch)
    assert catalog_roots.tenant() == "00000000-0000-4000-8000-0000000000cc"


def test_a_project_in_another_directory_keeps_its_work_folder_in_the_catalog(catalog_root, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    guid = "00000000-0000-4000-8000-000000000009"
    folder = make_project(catalog_root, catalog_layout.SEMANTIC_MODELS_DIR, guid, f"name: Away\nworkspace: {WORKSPACE}\n", elsewhere)
    found = opening.open_project(folder)
    assert found.work == catalog_root / "projects" / "semantic-models" / guid / ".spotultra" and found.kind == "semantic-models"
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / "spotultra.yaml").write_text((folder / "spotultra.yaml").read_text())
    with pytest.raises(ProjectError, match="this is a copy, or the folder moved"):
        opening.open_project(copy)
    (copy / "spotultra.yaml").write_text(f"name: Away\nworkspace: {WORKSPACE}\n")
    with pytest.raises(ProjectError, match="has no `project` key"):
        opening.open_project(copy)


def test_names_where_guids_belong_are_refused(project_dir):
    (project_dir / "spotultra.yaml").write_text(f"project: {MODEL_PROJECT}\nname: Shop\nworkspace: My Workspace\n")
    with pytest.raises(ProjectError, match="must hold a GUID"):
        opening.open_project(project_dir)


def test_init_asks_where_the_project_is_developed_and_records_it(catalog_root, tmp_path):
    from spotultra.commands.develop.init import command as init

    with pytest.raises(ProjectError, match="develop them in the Spotultra catalog or in a folder they"):
        init.run(None, False, "sql", ["Server=s", "Database=d"], WORKSPACE)
    init.run(str(tmp_path / "mine"), False, "sql", ["Server=s", "Database=d"], WORKSPACE, name="Mine")
    found = opening.open_project(tmp_path / "mine")
    record = json.loads((found.home / "project.json").read_text())
    assert record == {"project": found.guid, "kind": "semantic-models", "directory": str((tmp_path / "mine").resolve())}
    init.run(str(tmp_path / "mine"), False, "sql", ["Server=s", "Database=d"], WORKSPACE, name="Mine", force=True)
    assert opening.open_project(tmp_path / "mine").guid == found.guid
    init.run(None, True, "sql", ["Server=s", "Database=d"], WORKSPACE, name="Here")
    homes = sorted(p.name for p in (catalog_root / "projects" / "semantic-models").iterdir())
    assert len(homes) == 2 and found.guid in homes


def test_connection_add_reads_the_tenants_list_and_refuses_an_unlisted_guid(catalog_root, tenant, capsys):
    from spotultra.core import datasource

    datasource.create(catalog_root, "Lake", "files", [], None)
    guid = "00000000-0000-4000-8000-0000000000ee"
    tenant.connections = [{"id": guid, "displayName": "lake", "connectionDetails": {"type": "AzureDataLakeStorage", "path": "https://a/b"}}]
    code, printed, _ = drive(["connection", "add", guid, "--data-source", "Lake"], tenant, capsys)
    assert code == 0 and printed["connection_id"] == guid and printed["tenant_id"] == "00000000-0000-4000-8000-0000000000cc"
    missing = "00000000-0000-4000-8000-0000000000ef"
    code, _, err = drive(["connection", "add", missing, "--data-source", "Lake"], tenant, capsys)
    assert code == 2 and "lists no connection" in err
    assert not (catalog_root / "data-sources" / "connections" / missing).exists()


def test_settings_follow_the_installed_file(tmp_path, monkeypatch):
    from spotultra import config

    data = install_data_folder(tmp_path / "one", monkeypatch)
    assert Path(config.get("mcp", "data_root")) == data
    data = install_data_folder(tmp_path / "two", monkeypatch)
    assert Path(config.get("mcp", "data_root")) == data
    assert Tenant(data).root == data / "downloads" / "cli"


def test_connections_tenant_lists_the_tenants_connections_from_anywhere(catalog_root, tenant, capsys, tmp_path, monkeypatch):
    details = {"type": "AzureDataLakeStorage", "path": "https://a/b"}
    tenant.connections = [
        {
            "id": "00000000-0000-4000-8000-0000000000ee",
            "displayName": "lake",
            "connectivityType": "ShareableCloud",
            "connectionDetails": details,
            "credentialDetails": {"credentialType": "WorkspaceIdentity", "singleSignOnType": "None", "skipTestConnection": False},
            "gatewayId": None,
            "privacyLevel": "Organizational",
        },
        {"id": "00000000-0000-4000-8000-0000000000ef", "displayName": "lake oauth", "connectivityType": "ShareableCloud", "connectionDetails": details},
    ]
    monkeypatch.chdir(tmp_path)
    code, printed, _ = drive(["connections", "--tenant"], tenant, capsys)
    shared = {"connectivity": "ShareableCloud", **details}
    assert code == 0 and printed == [
        {"connection_id": "00000000-0000-4000-8000-0000000000ee", "name": "lake", "credential": "WorkspaceIdentity", **shared},
        {"connection_id": "00000000-0000-4000-8000-0000000000ef", "name": "lake oauth", "credential": None, **shared},
    ]
    code, _, err = drive(["connections"], tenant, capsys)
    assert code == 2 and "`spotultra connections --tenant` lists the tenant's connections" in err


def test_workspaces_looks_a_workspace_up_by_name_and_creates_nothing(catalog_root, tenant, capsys, tmp_path, monkeypatch):
    one, two, three = (f"00000000-0000-4000-8000-00000000000{n}" for n in (1, 2, 3))
    tenant.workspaces = [{"id": one, "name": "Sales"}, {"id": two, "name": "Twin"}, {"id": three, "name": "twin"}]
    monkeypatch.chdir(tmp_path)
    code, printed, _ = drive(["workspaces", "sales"], tenant, capsys)
    assert code == 0 and printed["exists"] is True and printed["workspaces"] == [{"workspace_id": one, "name": "Sales"}] and one in printed["next"]
    code, printed, _ = drive(["workspaces", "Twin"], tenant, capsys)
    assert code == 0 and printed["exists"] is True and {w["workspace_id"] for w in printed["workspaces"]} == {two, three} and "ask the user" in printed["next"]
    code, printed, _ = drive(["workspaces", "Missing"], tenant, capsys)
    assert code == 0 and printed == {"name": "Missing", "exists": False, "workspaces": [], "next": printed["next"]} and "nothing was created" in printed["next"]
    assert {tool for tool, _ in tenant.calls} == {"find_workspaces"} and len(tenant.workspaces) == 3
