import json
from pathlib import Path

import pytest
from conftest import MODEL_PROJECT, WORKSPACE, Tenant, drive, install_data_folder, make_project

from spotultra.cli import app
from spotultra.commands.shared import session, state
from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import roots as catalog_roots
from spotultra.errors import ProjectError


def _pause(argv: list[str], capsys) -> dict:
    app.main([*argv, "--json"])
    return json.loads(capsys.readouterr().out)


def test_a_command_that_needs_the_tenant_asks_for_authorization_first(project_dir, capsys):
    paused = _pause(["model", "deploy", "-p", str(project_dir)], capsys)["needs_user"]
    assert paused["workspace"] == WORKSPACE and paused["subject"]["project"] == MODEL_PROJECT
    assert paused["then"][-1] == "--authorized-by-user" and "--run-id" not in paused["then"]
    assert not (project_dir / ".spotultra" / "run").exists()


def test_the_instruction_names_the_steps_the_start_token_and_the_then_command(project_dir, capsys):
    needs = _pause(["model", "deploy", "-p", str(project_dir), "--authorized-by-user"], capsys)["needs_mcp"]
    assert needs["run_id"] is None and needs["start_token"]
    assert [(s["step"], s["server"], s["tool"]) for s in needs["steps"]] == [
        (1, "spotultra/cli", "deploy_item"),
        (2, "spotultra/cli", "read_data_sources"),
        (3, "spotultra/cli", "read_connections"),
    ]
    assert needs["steps"][1]["arguments"]["item"] == {"from_step": 1, "value": "item_id"}
    assert needs["then"][-2:] == ["--run-id", {"from_step": 1, "value": "run_id"}]
    assert "--authorized-by-user" not in needs["then"] and needs["then"][needs["then"].index("-p") + 1] == str(project_dir)
    work = project_dir / ".spotultra"
    record = json.loads((work / "run" / "run.json").read_text())
    assert record["command"] == "model" and record["run_id"] is None and record["start_token"] == needs["start_token"]
    assert (work / "request" / "001-deploy_item.json").is_file() and any((work / "payload").iterdir())
    held = json.loads((project_dir / "project.json").read_text())
    assert held["authorized_workspace"] == WORKSPACE and held["authorized_utc"]


def test_a_command_finishes_from_the_saved_answers_and_records_the_item_by_kind(project_dir, tenant, capsys):
    code, printed, _ = drive(["model", "deploy", "-p", str(project_dir)], tenant, capsys)
    assert code == 0 and printed["created"] is True and printed["refresh"]["status"] == "Completed"
    recorded = state.item(session.open_project(project_dir), "semantic_model")
    assert recorded["item_id"] == printed["id"] and recorded["workspace_id"] == WORKSPACE and recorded["name"] == printed["model"]
    entry = json.loads((project_dir.parents[2] / catalog_layout.INVENTORY_FILE).read_text())["deployed"][0]
    assert (entry["project"], entry["kind"], entry["item_id"]) == (MODEL_PROJECT, "semantic_model", printed["id"])
    tenant.calls.clear()
    code, printed, _ = drive(["model", "deploy", "-p", str(project_dir)], tenant, capsys)
    assert printed["created"] is False and tenant.calls[0] == ("deploy_item", {"type": "SemanticModel", "workspace": WORKSPACE, "item": recorded["item_id"]})


def test_a_run_id_of_another_run_or_command_is_refused(project_dir, tenant, capsys):
    needs = _pause(["model", "deploy", "-p", str(project_dir), "--authorized-by-user"], capsys)["needs_mcp"]
    run_id = tenant.serve(needs)
    with pytest.raises(SystemExit):
        app.main(["model", "deploy", "-p", str(project_dir), "--run-id", "other"])
    assert "is not this run's" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        app.main(["model", "deploy", "--no-refresh", "-p", str(project_dir), "--run-id", run_id])
    assert "belongs to another command" in capsys.readouterr().err


def test_local_files_changed_after_the_run_started_are_refused(project_dir, tenant, capsys):
    needs = _pause(["model", "deploy", "-p", str(project_dir), "--authorized-by-user"], capsys)["needs_mcp"]
    run_id = tenant.serve(needs)
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("Amount: decimal", "Amount: {type: decimal, desc: Net.}"))
    with pytest.raises(SystemExit):
        app.main(["model", "deploy", "-p", str(project_dir), "--run-id", run_id])
    assert "local files changed after this run started" in capsys.readouterr().err


def test_a_running_step_is_followed_by_its_status_tool(project_dir, tenant, capsys):
    needs = _pause(["model", "deploy", "-p", str(project_dir), "--authorized-by-user"], capsys)["needs_mcp"]
    run_id = tenant.serve(needs)
    outcome_file = tenant.root / "project" / "semantic-models" / MODEL_PROJECT / "outcome.json"
    outcome = json.loads(outcome_file.read_text())
    outcome["steps"]["1"] = {"tool": "deploy_item", "status": "running", "status_tool": "deploy_status", "wait_seconds": 10}
    outcome_file.write_text(json.dumps(outcome))
    again = _pause(["model", "deploy", "-p", str(project_dir), "--run-id", run_id], capsys)["needs_mcp"]
    assert again["run_id"] == run_id and again["wait_seconds"] == 10
    assert (again["steps"][0]["step"], again["steps"][0]["tool"], again["steps"][0]["arguments"]) == (1, "deploy_status", {})


def test_an_uncertain_change_stops_with_exit_code_2(project_dir, tenant, capsys):
    tenant.failures["deploy_item"] = {"code": "outcome_uncertain", "message": "sent, no answer"}
    needs = _pause(["model", "deploy", "-p", str(project_dir), "--authorized-by-user"], capsys)["needs_mcp"]
    run_id = tenant.serve(needs)
    outcome_file = tenant.root / "project" / "semantic-models" / MODEL_PROJECT / "outcome.json"
    outcome = json.loads(outcome_file.read_text())
    outcome["steps"]["1"]["status"] = "uncertain"
    outcome_file.write_text(json.dumps(outcome))
    with pytest.raises(SystemExit) as stopped:
        app.main(["model", "deploy", "-p", str(project_dir), "--run-id", run_id])
    assert stopped.value.code == 2 and "may or may not have made its change" in capsys.readouterr().err


def test_an_own_item_gone_from_the_tenant_is_forgotten(project_dir, tenant, capsys):
    drive(["model", "deploy", "-p", str(project_dir)], tenant, capsys)
    tenant.failures["deploy_item"] = {"code": "item_not_found", "message": "gone"}
    code, _, err = drive(["model", "deploy", "-p", str(project_dir)], tenant, capsys)
    assert code == 2 and "no longer in the tenant" in err
    assert "item_id" not in state.item(session.open_project(project_dir), "semantic_model")
    tenant.failures.clear()
    code, printed, _ = drive(["model", "deploy", "-p", str(project_dir)], tenant, capsys)
    assert printed["created"] is True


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
    with pytest.raises(ProjectError, match=r"not set up.*spotultra_status"):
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
    found = session.open_project(folder)
    assert found.work == catalog_root / "projects" / "semantic-models" / guid / ".spotultra" and found.kind == "semantic-models"
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / "spotultra.yaml").write_text((folder / "spotultra.yaml").read_text())
    with pytest.raises(ProjectError, match="this is a copy, or the folder moved"):
        session.open_project(copy)
    (copy / "spotultra.yaml").write_text(f"name: Away\nworkspace: {WORKSPACE}\n")
    with pytest.raises(ProjectError, match="has no `project` key"):
        session.open_project(copy)


def test_names_where_guids_belong_are_refused(project_dir):
    (project_dir / "spotultra.yaml").write_text(f"project: {MODEL_PROJECT}\nname: Shop\nworkspace: My Workspace\n")
    with pytest.raises(ProjectError, match="must hold a GUID"):
        session.open_project(project_dir)


def test_init_asks_where_the_project_is_developed_and_records_it(catalog_root, tmp_path):
    from spotultra.commands.develop import init

    with pytest.raises(ProjectError, match="develop this project in the Spotultra catalog or in another directory"):
        init.run(None, False, "sql", ["Server=s", "Database=d"], WORKSPACE)
    init.run(str(tmp_path / "mine"), False, "sql", ["Server=s", "Database=d"], WORKSPACE, name="Mine")
    found = session.open_project(tmp_path / "mine")
    record = json.loads((found.home / "project.json").read_text())
    assert record == {"project": found.guid, "kind": "semantic-models", "directory": str((tmp_path / "mine").resolve())}
    init.run(str(tmp_path / "mine"), False, "sql", ["Server=s", "Database=d"], WORKSPACE, name="Mine", force=True)
    assert session.open_project(tmp_path / "mine").guid == found.guid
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
