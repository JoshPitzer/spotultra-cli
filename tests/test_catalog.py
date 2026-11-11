import json
import shutil
import uuid
from pathlib import Path

import pytest
import yaml
from PIL import Image

from spotultra import cli, config
from spotultra.commands import capabilities, operate
from spotultra.commands import catalog as catalog_cmd
from spotultra.core import catalog, connection, naming
from spotultra.errors import ProjectError

TENANT = "11111111-1111-4111-8111-111111111111"


@pytest.fixture(autouse=True)
def active_tenant():
    with config.scope({"tenant": {"id": TENANT}}):
        yield


@pytest.fixture
def pointer(tmp_path, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(tmp_path / "dot"))
    monkeypatch.delenv("SPOTULTRA_CATALOG", raising=False)
    return tmp_path / "dot" / catalog.POINTER_FILE


@pytest.fixture
def location(tmp_path):
    where = tmp_path / "projects"
    where.mkdir()
    (where / "other-repo").mkdir()
    (where / "notes.txt").write_text("sibling")
    return where


def test_init_creates_the_catalog_inside_the_chosen_location_beside_siblings(location, pointer):
    result = catalog_cmd.init(str(location), chosen_by_user=True)
    root = Path(result["catalog"])
    assert root == location / catalog.CATALOG_DIR
    assert sorted(p.name for p in location.iterdir()) == sorted(["other-repo", "notes.txt", catalog.CATALOG_DIR])
    assert (location / "notes.txt").read_text() == "sibling"
    assert sorted(p.name for p in root.iterdir()) == sorted(
        [
            catalog.DATA_SOURCES_DIR,
            catalog.REQUIREMENTS_DIR,
            catalog.PROJECTS_DIR,
            catalog.SCAFFOLD_FILE,
            catalog.INVENTORY_FILE,
            catalog.README_FILE,
            catalog.SETTINGS_DIR,
        ]
    )
    assert catalog.naming_path(root).read_text() == (catalog.settings_source() / catalog.NAMING_FILE).read_text()
    templates = root / catalog.SETTINGS_DIR / catalog.REPORT_TEMPLATES_DIR
    index = json.loads((templates / catalog.REPORT_TEMPLATES_FILE).read_text())
    template = catalog.report_template_dir(root)
    assert set(index) == {"default"} and template == templates / index["default"] and uuid.UUID(template.name)
    assert sorted(p.name for p in templates.iterdir()) == sorted(
        [catalog.REPORT_TEMPLATES_FILE, catalog.PALETTE_BASELINE_FILE, catalog.LOGOS_DIR, template.name]
    )
    theme = yaml.safe_load((template / "theme.yaml").read_text())
    assert yaml.safe_load((templates / catalog.PALETTE_BASELINE_FILE).read_text()) == {"primary": theme["data_colors"][0], "colors": theme["colors"]}
    for kind in catalog.TEMPLATE_FILES:
        shipped = catalog.settings_source() / catalog.REPORT_TEMPLATES_DIR / catalog.DEFAULT_TEMPLATE / f"{kind}.yaml"
        assert (template / f"{kind}.yaml").read_text() == shipped.read_text()
    record = json.loads((template / catalog.TEMPLATE_RECORD).read_text())
    assert set(record) == {"report_template", "name", "created_utc", "modified_utc"}
    assert record["report_template"] == template.name and record["name"] == catalog.DEFAULT_TEMPLATE
    assert record["created_utc"] == record["modified_utc"] and record["created_utc"].endswith("Z")
    assert sorted(p.name for p in template.iterdir()) == sorted(
        [catalog.TEMPLATE_RECORD, catalog.ASSETS_DIR, *(f"{kind}.yaml" for kind in catalog.TEMPLATE_FILES)]
    )
    assert (template / catalog.ASSETS_DIR).is_dir() and not any((template / catalog.ASSETS_DIR).iterdir())
    assert (root / catalog.SETTINGS_DIR / catalog.SETTINGS_README).read_text().startswith("# SpotUltra catalog settings")
    assert sorted(p.name for p in (root / catalog.SETTINGS_DIR).iterdir()) == sorted(
        [catalog.SETTINGS_README, catalog.NAMING_FILE, "preview", catalog.REPORT_TEMPLATES_DIR, Path(catalog.VISUAL_AUTHORING_FILE).parts[0]]
    )
    assert sorted(p.name for p in (root / catalog.DATA_SOURCES_DIR).iterdir()) == sorted([catalog.CONNECTIONS_DIR, catalog.MAPPING_FILE])
    assert sorted(p.name for p in (root / catalog.PROJECTS_DIR).iterdir()) == sorted([catalog.SEMANTIC_MODELS_DIR, catalog.INTERACTIVE_REPORTS_DIR])
    assert list((root / catalog.REQUIREMENTS_DIR).iterdir()) == []
    scaffold = json.loads((root / catalog.SCAFFOLD_FILE).read_text())
    assert set(scaffold) == {"scaffold_version", "created_utc", "tenant_id", "os"} and scaffold["os"] == catalog.host_os()
    assert scaffold["scaffold_version"] == catalog.SCAFFOLD_VERSION and scaffold["tenant_id"] and scaffold["created_utc"].endswith("Z")
    assert json.loads((root / catalog.INVENTORY_FILE).read_text()) == {"deployed": []}
    assert json.loads((root / catalog.DATA_SOURCES_DIR / catalog.MAPPING_FILE).read_text()) == {}
    assert (root / catalog.README_FILE).read_text() == catalog.readme() and catalog.readme().startswith("# SpotUltra")
    assert json.loads(pointer.read_text())["catalog"] == str(root)
    assert "spotultra catalog status" in result["next"] and "guide" not in result["next"]


def test_init_refuses_a_missing_location_an_existing_catalog_and_a_busy_catalog_dir(location, tmp_path, pointer):
    with pytest.raises(ProjectError, match="not an existing directory"):
        catalog_cmd.init(str(tmp_path / "nowhere"), chosen_by_user=True)
    catalog_cmd.init(str(location), chosen_by_user=True)
    with pytest.raises(ProjectError, match="already a SpotUltra catalog"):
        catalog_cmd.init(str(location), chosen_by_user=True)
    busy = tmp_path / "busy"
    (busy / catalog.CATALOG_DIR).mkdir(parents=True)
    (busy / catalog.CATALOG_DIR / "x.txt").write_text("x")
    with pytest.raises(ProjectError, match="exists and is not empty"):
        catalog_cmd.init(str(busy), chosen_by_user=True)
    before = catalog.report_template_dir(location / catalog.CATALOG_DIR)
    rewritten = catalog_cmd.init(str(location), chosen_by_user=True, force=True)
    assert rewritten["scaffold_version"] == catalog.SCAFFOLD_VERSION
    templates = location / catalog.CATALOG_DIR / catalog.SETTINGS_DIR / catalog.REPORT_TEMPLATES_DIR
    assert catalog.report_template_dir(location / catalog.CATALOG_DIR) == before
    assert sorted(p.name for p in templates.iterdir()) == sorted([catalog.REPORT_TEMPLATES_FILE, catalog.PALETTE_BASELINE_FILE, catalog.LOGOS_DIR, before.name])


def test_init_with_a_location_but_no_assertion_is_refused(location, pointer):
    with pytest.raises(ProjectError, match=r"must be the user's choice.*--chosen-by-user.*Never choose the location yourself"):
        catalog_cmd.init(str(location))
    assert not (location / catalog.CATALOG_DIR).exists()


def test_init_without_a_location_asks_the_user_or_refuses_without_a_terminal(location, pointer, monkeypatch):
    asked = []

    def ask(question):
        asked.append(question)
        return str(location)

    result = catalog_cmd.init(None, ask=ask)
    assert len(asked) == 1 and "Where should the SpotUltra catalog go" in asked[0] and catalog.CATALOG_DIR in asked[0]
    assert Path(result["catalog"]) == location / catalog.CATALOG_DIR
    with pytest.raises(ProjectError, match="no location given"):
        catalog_cmd.init(None, ask=lambda q: "   ")
    monkeypatch.setattr("sys.stdin", type("NoTTY", (), {"isatty": staticmethod(lambda: False)})())
    with pytest.raises(ProjectError, match=r"the user chooses it: ask them.*--chosen-by-user.*Never choose the location yourself"):
        catalog_cmd.init(None)


def test_resolve_walks_up_then_env_then_pointer(location, tmp_path, pointer, monkeypatch):
    root = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
    nested = root / catalog.PROJECTS_DIR / catalog.SEMANTIC_MODELS_DIR / "77d64341-dc47-4f84-a519-d8579cff221e"
    nested.mkdir(parents=True)
    assert catalog.resolve(start=nested) == root
    assert catalog.resolve(start=location / "other-repo") == root
    assert catalog.resolve(start=location / "other-repo" / "deeper") == root
    assert catalog.resolve(start=tmp_path / "elsewhere") == root
    pointer.unlink()
    assert catalog.resolve(start=location / "other-repo") == root
    assert json.loads(pointer.read_text())["catalog"] == str(root)
    pointer.write_text(json.dumps({"catalog": str(tmp_path / "old-style" / catalog.CATALOG_DIR), "remembered_utc": "2026-01-01T00:00:00Z"}))
    assert catalog.resolve(start=location / "other-repo") == root
    assert [e["catalog"] for e in json.loads(pointer.read_text())[catalog.KNOWN_KEY]] == [str(root), str(tmp_path / "old-style" / catalog.CATALOG_DIR)]
    pointer.unlink()
    with pytest.raises(ProjectError, match=r"no SpotUltra catalog found: ask the user.*--chosen-by-user"):
        catalog.resolve(start=tmp_path / "elsewhere")
    monkeypatch.setenv("SPOTULTRA_CATALOG", str(root))
    assert catalog.resolve(start=tmp_path) == root
    monkeypatch.setenv("SPOTULTRA_CATALOG", str(location))
    with pytest.raises(ProjectError, match="not a SpotUltra catalog"):
        catalog.resolve(start=tmp_path)


def test_pointer_keeps_every_catalog_and_reports_the_ones_that_are_gone(location, tmp_path, pointer, monkeypatch):
    first = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
    second_home = tmp_path / "second"
    second_home.mkdir()
    second = Path(catalog_cmd.init(str(second_home), chosen_by_user=True)["catalog"])
    data = json.loads(pointer.read_text())
    assert data["catalog"] == str(second) and [e["catalog"] for e in data[catalog.KNOWN_KEY]] == [str(second), str(first)]
    assert catalog.resolve(start=tmp_path / "elsewhere") == second
    shutil.rmtree(second)
    assert catalog.known() == ([first], [second])
    assert catalog.resolve(start=tmp_path / "elsewhere") == first
    report = catalog_cmd.status(str(first))
    assert report["missing_catalogs"] == [str(second)] and "other_catalogs" not in report
    shutil.rmtree(first)
    with pytest.raises(ProjectError, match=f"remembered but no longer present: {second}, {first}\\): ask the user"):
        catalog.resolve(start=tmp_path / "elsewhere")


def test_status_counts_folders_and_reports_missing_ones(location, pointer):
    root = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
    (root / catalog.PROJECTS_DIR / catalog.SEMANTIC_MODELS_DIR / "77d64341-dc47-4f84-a519-d8579cff221e").mkdir()
    (root / catalog.DATA_SOURCES_DIR / catalog.CONNECTIONS_DIR / "7d772092-f97d-4172-8457-3b8836190858").mkdir()
    (root / catalog.DATA_SOURCES_DIR / catalog.CONNECTIONS_DIR / "2cd8203e-f35f-474f-9e35-9f788b6ae031").mkdir()
    status = catalog_cmd.status(str(root))
    assert status["counts"] == {
        f"{catalog.DATA_SOURCES_DIR}/{catalog.CONNECTIONS_DIR}": 2,
        catalog.DATA_SOURCES_DIR: 0,
        catalog.REQUIREMENTS_DIR: 0,
        f"{catalog.PROJECTS_DIR}/{catalog.SEMANTIC_MODELS_DIR}": 1,
        f"{catalog.PROJECTS_DIR}/{catalog.INTERACTIVE_REPORTS_DIR}": 0,
    }
    assert status["deployed"] == 0 and status["scaffold_version"] == status["current_version"] and status["tenant_id"]
    assert "workspace" not in status and "workflow" not in status
    (root / catalog.REQUIREMENTS_DIR).rmdir()
    assert catalog_cmd.status(str(root))["missing"] == [catalog.REQUIREMENTS_DIR]
    (root / catalog.SCAFFOLD_FILE).write_text("{}")
    with pytest.raises(ProjectError, match="scaffold_version"):
        catalog_cmd.status(str(root))


def test_cli_run_routes_a_bare_init_path_to_the_refusal_and_the_flag_to_create(location, pointer):
    with pytest.raises(ProjectError, match="must be the user's choice"):
        catalog_cmd.run("init", str(location), None, False)
    assert Path(catalog_cmd.run("init", None, str(location), False)["catalog"]) == location / catalog.CATALOG_DIR


def test_cli_parses_catalog_commands():
    args = cli.parser().parse_args(["catalog", "init", "--chosen-by-user", "/tmp/x", "--force"])
    assert (args.action, args.path, args.chosen_by_user, args.force) == ("init", None, "/tmp/x", True)
    assert cli.parser().parse_args(["catalog", "init"]).chosen_by_user is None
    assert cli.parser().parse_args(["catalog", "init", "/tmp/x"]).path == "/tmp/x"
    assert not hasattr(args, "workspace") and not hasattr(args, "workflow")
    args = cli.parser().parse_args(["catalog", "status"])
    assert args.action == "status" and args.path is None
    assert cli.parser().parse_args(["catalog"]).action is None
    with pytest.raises(SystemExit):
        cli.parser().parse_args(["home"])
    reference = cli.reference()
    assert "spotultra catalog" not in reference


def test_front_door_texts_are_separate_from_the_guide():
    about, steps, guide = operate.about(), catalog_cmd.steps(), operate.guide(reference=cli.reference())
    assert about.startswith("# SpotUltra") and "SpotUltra catalog" in about and about == catalog.readme() and "home" not in about.lower()
    assert "spotultra catalog init" in cli.parser().description and "user chooses" in cli.parser().description
    assert steps.startswith("# First run") and "spotultra catalog status" in steps and "spotultra catalog init" not in steps
    first = catalog_cmd.next_texts()["no_catalog"]
    assert "spotultra catalog init --chosen-by-user <location>" in first and "Never choose the location yourself" in first and catalog.CATALOG_DIR in first
    assert "spotultra auth" not in steps and "spotultra connections" not in steps and "spotultra init" not in steps
    for text in (steps, cli.parser().description):
        assert "own terminal" not in text and "have the user run" not in text.lower() and "for the agent" not in text.lower()
    assert "spotultra about" not in guide and "`spotultra catalog` first" in guide and "spotultra auth status" not in guide
    for name in ("about", "catalog"):
        assert cli.parser().parse_args([name]).command == name
    with pytest.raises(SystemExit):
        cli.parser().parse_args(["setup"])


@pytest.mark.parametrize("arguments", [[], ["--json"]])
def test_bare_spotultra_prints_the_top_level_alone_without_running_catalog(capsys, monkeypatch, arguments):
    monkeypatch.setattr(catalog_cmd, "report", lambda *a: pytest.fail("the top level must not start the catalog report"))
    monkeypatch.setattr("spotultra.service.auth.status", lambda: pytest.fail("the top level must not inspect sign-in"))
    monkeypatch.setattr("spotultra.core.catalog.resolve", lambda *a: pytest.fail("the top level must print before a catalog is resolved"))
    cli.main(arguments)
    out = capsys.readouterr().out
    top = capabilities.run()
    if arguments:
        assert json.loads(out) == top
    assert all(category["title"] in out and category["does"] in out for category in top["categories"])
    assert "spotultra capabilities <category>" in out
    assert "usage:" not in out and "report-template" not in out and "from-image" not in out


def test_catalog_readme_describes_the_scaffold_it_creates(location, pointer):
    root = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
    text = (root / catalog.README_FILE).read_text()
    for name in (
        catalog.CATALOG_DIR,
        catalog.SCAFFOLD_FILE,
        catalog.INVENTORY_FILE,
        f"{catalog.DATA_SOURCES_DIR}/",
        catalog.MAPPING_FILE,
        "<data-source-id>/",
        "data-source.json",
        f"{catalog.CONNECTIONS_DIR}/",
        f"{catalog.REQUIREMENTS_DIR}/",
        f"{catalog.PROJECTS_DIR}/",
        f"{catalog.SEMANTIC_MODELS_DIR}/",
        f"{catalog.INTERACTIVE_REPORTS_DIR}/",
    ):
        assert name in text
    assert "scaffold_version, created_utc, tenant_id" in text
    assert "## Extracted items" in text and all(key in text for key in ("`id`", "`text`", "`sources`", "`sha256`", "`where`", "`object`", "`labels`"))
    assert (
        "Extracted items" in catalog_cmd.next_texts()["no_source_documentation"]
        and 'data-source add "<name>"' in catalog_cmd.next_texts()["no_source_documentation"]
    )


def _fake_fabric(monkeypatch):
    import types

    from spotultra.commands import operate as operate_cmd

    monkeypatch.setattr(operate_cmd, "fabric", types.SimpleNamespace(workspace_id=lambda w: "ws", find=lambda *a: None))


def test_catalog_report_states_where_things_stand_and_picks_the_next_step(location, tmp_path, pointer, monkeypatch):
    from spotultra.commands import datasource as datasource_cmd
    from spotultra.commands import operate as operate_cmd
    from spotultra.commands import requirement as requirement_cmd

    monkeypatch.chdir(tmp_path)
    _fake_fabric(monkeypatch)
    monkeypatch.setattr("spotultra.service.auth.status", lambda: {"user": None})
    text = catalog_cmd.report()
    assert text.startswith("# First run") and "## State" in text and "catalog: null" in text and text.rstrip().endswith(catalog_cmd.next_texts()["no_catalog"])
    root = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
    report = catalog_cmd.report(as_json=True)
    assert report["state"]["catalog"] == str(root) and report["state"]["requirements"] == [] and report["next"] == catalog_cmd.next_texts()["not_signed_in"]
    monkeypatch.setattr("spotultra.service.auth.status", lambda: {"user": "someone@example.com", "signed_in": True, "tenant_id": TENANT})
    assert catalog_cmd.report(as_json=True)["next"] == catalog_cmd.next_texts()["no_requirement"]

    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    report = catalog_cmd.report(as_json=True)
    assert report["next"].startswith(f"requirement {rid} holds nothing yet") and f"requirement add {rid}" in report["next"]
    sha = requirement_cmd.run("add", rid, None, "We need pipeline by stage from the CRM.")["sha256"]
    report = catalog_cmd.report(as_json=True)
    assert report["state"]["requirements"][0]["requirement"] == rid and report["state"]["requirements"][0]["data_sources"] == []
    assert report["next"].startswith(f"requirement {rid} has raw items but no checked overview") and "field: name" in report["next"]
    assert "nothing is read from them mechanically" in report["next"] and f"requirement check {rid}" in report["next"]
    home = root / catalog.REQUIREMENTS_DIR / rid
    (home / "extracted" / "overview" / "overview.yaml").write_text(f"- {{id: OV1, field: name, text: Pipeline View, sources: [{{sha256: {sha}}}]}}\n")
    requirement_cmd.run("check", rid, None, None)
    report = catalog_cmd.report(as_json=True)
    assert report["state"]["requirements"][0]["name"] == "Pipeline View"
    assert (
        report["next"].startswith(f"requirement {rid} (Pipeline View)")
        and "names no data source yet" in report["next"]
        and "next_project" not in report["state"]
    )
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    assert "names no data source yet" in catalog_cmd.report(as_json=True)["next"]
    (home / "extracted" / "sources" / "sources.yaml").write_text(f"- {{id: SRC1, data_source: {crm}, text: The CRM., sources: [{{sha256: {sha}}}]}}\n")
    requirement_cmd.run("check", rid, None, None)
    report = catalog_cmd.report(as_json=True)
    assert report["state"]["requirements"][0]["data_sources"] == [{"data_source": crm, "name": "Halverson CRM", "connections": [], "documents": 0}]
    assert "records no connection that reaches it" in report["next"] and 'connection add <connection-id> --data-source "Halverson CRM"' in report["next"]
    from spotultra.commands import connection as connection_cmd

    tenant = [
        {
            "id": "11111111-1111-1111-1111-111111111111",
            "displayName": "HF-CRM",
            "connectivityType": "ShareableCloud",
            "connectionDetails": {"type": "SQL", "path": "server.database.windows.net,1433;CRM"},
        }
    ]
    connection_cmd.run("add", tenant[0]["id"], "Halverson CRM", fetch=lambda: tenant)
    report = catalog_cmd.report(as_json=True)
    assert report["state"]["requirements"][0]["data_sources"][0]["connections"] == [{"connection": tenant[0]["id"], "profile": False}]
    assert (
        "none is profiled yet" in report["next"] and f"reached by connection(s) {tenant[0]['id']}" in report["next"] and "connection discover" in report["next"]
    )
    (connection.home(root, tenant[0]["id"]) / "profile.md").write_text("# Source profile\n")
    report = catalog_cmd.report(as_json=True)
    assert report["state"]["connections"][0]["profile"] is True
    assert (
        "What the profile cannot give is meaning" in report["next"]
        and "do not ask the user for a data dictionary" in report["next"]
        and "next_project" not in report["state"]
    )
    datasource_cmd.run("add", "Halverson CRM", None, None, None, None, None, "The CRM holds accounts, opportunities and activities.")
    report = catalog_cmd.report(as_json=True)
    assert "is documented and has no project" in report["next"] and f"--requirement {rid}" in report["next"]
    assert report["state"]["next_project"] == {"requirement": rid, "name": "Pipeline View", "kind": catalog.SEMANTIC_MODELS_DIR}

    operate_cmd.init(None, "adls-csv", ["SourceUrl=https://lake/silver/crm"], "WS", requirement_ref=rid)
    report = catalog_cmd.report(as_json=True)
    registered = report["state"]["requirements"][0]["projects"][catalog.SEMANTIC_MODELS_DIR]
    assert (
        len(registered) == 1
        and registered[0]["built"] is False
        and Path(registered[0]["folder"]).parent == root / catalog.PROJECTS_DIR / catalog.SEMANTIC_MODELS_DIR
    )
    folder = Path(registered[0]["folder"])
    assert report["next"].startswith(f"project {folder} of requirement {rid}") and "Do not build it yourself" in report["next"]
    assert report["state"]["build"] == {"project": str(folder), "requirement": rid} and "unregistered_projects" not in report["state"]
    brief = report["brief"]
    assert (
        brief.startswith("# Build brief")
        and str(folder) in brief
        and f"{home}/extracted/" in brief
        and f"`{root / catalog.DATA_SOURCES_DIR / crm}`" in brief
        and "{" not in brief
    )
    assert "spotultra guide -p" in brief and "Do not set a refresh schedule" in brief and f"`{connection.home(root, tenant[0]['id']) / 'profile.md'}`" in brief
    text = catalog_cmd.report()
    assert text.rstrip().endswith(brief.rstrip()) and "## Brief" in text
    (folder / catalog_cmd.EVIDENCE).mkdir(parents=True)
    (folder / ".spotultra" / "state.json").write_text(
        json.dumps({"SemanticModel:Pipeline Model": {"item_id": "m1", "workspace_id": "ws"}, "SemanticModel:X Discovery": {"item_id": "d1"}})
    )
    report = catalog_cmd.report(as_json=True)
    assert report["next"].startswith(f'the semantic model of requirement {rid} (Pipeline View) is built and deployed as "Pipeline Model" in workspace WS')
    assert (
        f'spotultra init --requirement {rid} --model "Pipeline Model" --workspace WS' in report["next"]
        and "Never put report.yaml in the model project" in report["next"]
    )
    assert report["state"]["next_project"] == {
        "requirement": rid,
        "name": "Pipeline View",
        "kind": catalog.INTERACTIVE_REPORTS_DIR,
        "model": "Pipeline Model",
        "workspace": "WS",
    }
    assert "brief" not in report and "build" not in report["state"]
    text = operate_cmd.init(None, None, [], "WS", None, None, False, "Pipeline Model", None, requirement_ref=rid)
    report = catalog_cmd.report(as_json=True)
    reports = report["state"]["requirements"][0]["projects"][catalog.INTERACTIVE_REPORTS_DIR]
    assert (
        len(reports) == 1
        and reports[0]["built"] is False
        and Path(reports[0]["folder"]).parent == root / catalog.PROJECTS_DIR / catalog.INTERACTIVE_REPORTS_DIR
    )
    report_folder = Path(reports[0]["folder"])
    assert str(report_folder) in text and yaml.safe_load((report_folder / "spotultra.yaml").read_text())["model_project"] == folder.name
    assert report["next"].startswith(f"project {report_folder} of requirement {rid}") and report["state"]["build"]["project"] == str(report_folder)
    brief = report["brief"]
    assert (
        brief.startswith("# Build brief: interactive report")
        and "`Pipeline Model` in workspace `WS`" in brief
        and str(report_folder) in brief
        and "{" not in brief
    )
    assert "spotultra dictionary" in brief and "Nothing here builds, deploys or refreshes the model" in brief
    (report_folder / catalog_cmd.EVIDENCE).mkdir(parents=True)
    report = catalog_cmd.report(as_json=True)
    assert report["next"] == catalog_cmd.next_texts()["built"] and "brief" not in report and "build" not in report["state"]
    (root / catalog.PROJECTS_DIR / catalog.INTERACTIVE_REPORTS_DIR / "22222222-2222-2222-2222-222222222222").mkdir()
    report = catalog_cmd.report(as_json=True)
    assert report["state"]["unregistered_projects"] == [
        str(root / catalog.PROJECTS_DIR / catalog.INTERACTIVE_REPORTS_DIR / "22222222-2222-2222-2222-222222222222")
    ]
    assert report["next"] == catalog_cmd.next_texts()["built"]
    assert set(catalog_cmd.next_texts()) == {
        "no_catalog",
        "not_signed_in",
        "no_requirement",
        "no_raw",
        "no_overview",
        "no_data_source",
        "no_report_project",
        "no_connection",
        "no_profile",
        "no_source_documentation",
        "no_project",
        "build",
        "built",
    }


def test_init_with_a_requirement_lives_in_the_catalog_and_is_registered(location, tmp_path, pointer, monkeypatch):
    from spotultra.commands import datasource as datasource_cmd
    from spotultra.commands import operate as operate_cmd
    from spotultra.commands import requirement as requirement_cmd
    from spotultra.core import project as project_spec
    from spotultra.core import requirement as requirement_core

    monkeypatch.chdir(tmp_path)
    _fake_fabric(monkeypatch)
    root = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    doc = tmp_path / "br.md"
    doc.write_text("# CRM Sales Analytics Business Requirements Document\n\nPipeline by stage.\n")
    sha = requirement_cmd.run("add", rid, str(doc), None)["sha256"]
    home = root / catalog.REQUIREMENTS_DIR / rid
    with pytest.raises(
        ProjectError, match=f"requirement {rid} has no project name.*field: name.*{home}/extracted/overview/overview.yaml.*requirement check {rid}"
    ):
        operate_cmd.init(None, "adls-csv", ["SourceUrl=u"], "WS", requirement_ref=rid)
    assert list((root / catalog.PROJECTS_DIR / catalog.SEMANTIC_MODELS_DIR).iterdir()) == []
    (home / "extracted" / "overview" / "overview.yaml").write_text(f"- {{id: OV1, field: name, text: CRM Sales Analytics, sources: [{{sha256: {sha}}}]}}\n")
    requirement_cmd.run("check", rid, None, None)
    with pytest.raises(ProjectError, match="names no data source"):
        operate_cmd.init(None, "adls-csv", ["SourceUrl=u"], "WS", requirement_ref=rid)
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    (home / "extracted" / "sources" / "sources.yaml").write_text(f"- {{id: SRC1, data_source: {crm}, text: The CRM., sources: [{{sha256: {sha}}}]}}\n")
    requirement_cmd.run("check", rid, None, None)

    text = operate_cmd.init(None, "adls-csv", ["SourceUrl=u"], "WS", requirement_ref=rid[:8])
    projects = requirement_core.projects_of(home)
    assert len(projects[catalog.SEMANTIC_MODELS_DIR]) == 1 and projects[catalog.INTERACTIVE_REPORTS_DIR] == []
    folder = root / catalog.PROJECTS_DIR / catalog.SEMANTIC_MODELS_DIR / projects[catalog.SEMANTIC_MODELS_DIR][0]
    settings = yaml.safe_load((folder / project_spec.PROJECT_FILE).read_text())
    assert (
        settings["name"] == "CRM Sales Analytics"
        and settings["requirement"] == rid
        and settings["data_sources"] == [crm]
        and settings["source"]["template"] == "adls-csv"
    )
    assert project_spec.load(folder).name == "CRM Sales Analytics"
    assert f"requirement: {rid} (CRM Sales Analytics); data sources: Halverson CRM; registered in {home / requirement_core.PROJECTS_FILE}" in text

    elsewhere = tmp_path / "chosen"
    operate_cmd.init(str(elsewhere), None, [], "WS", None, "Pipeline Review", False, "CRM Sales Analytics", None, requirement_ref="CRM Sales Analytics")
    assert yaml.safe_load((elsewhere / project_spec.PROJECT_FILE).read_text()) == {
        "name": "Pipeline Review",
        "workspace": "WS",
        "model": "CRM Sales Analytics",
        "requirement": rid,
    }
    assert requirement_core.projects_of(home)[catalog.INTERACTIVE_REPORTS_DIR] == ["chosen"]
    with pytest.raises(ProjectError, match="no requirement is 'nope'"):
        operate_cmd.init(None, "adls-csv", ["SourceUrl=u"], "WS", requirement_ref="nope")
    standalone = operate_cmd.init(str(tmp_path / "solo"), "adls-csv", ["SourceUrl=u"], "WS")
    assert "requirement:" not in standalone and "requirement" not in yaml.safe_load((tmp_path / "solo" / project_spec.PROJECT_FILE).read_text())


def test_deployments_from_catalog_projects_are_inventoried(location, tmp_path, pointer, monkeypatch):
    from spotultra.commands import datasource as datasource_cmd
    from spotultra.commands import operate as operate_cmd
    from spotultra.commands import requirement as requirement_cmd
    from spotultra.commands import state
    from spotultra.core import project as project_spec

    monkeypatch.chdir(tmp_path)
    _fake_fabric(monkeypatch)
    monkeypatch.setattr("spotultra.service.auth.status", lambda: {"user": "someone@example.com", "signed_in": True, "tenant_id": TENANT})
    root = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    sha = requirement_cmd.run("add", rid, None, "Pipeline by stage.")["sha256"]
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    (root / catalog.REQUIREMENTS_DIR / rid / "extracted" / "overview" / "overview.yaml").write_text(
        f"- {{id: OV1, field: name, text: CRM, sources: [{{sha256: {sha}}}]}}\n"
    )
    sources = root / catalog.REQUIREMENTS_DIR / rid / "extracted" / "sources" / "sources.yaml"
    sources.write_text(f"- {{id: SRC1, data_source: {crm}, text: The CRM., sources: [{{sha256: {sha}}}]}}\n")
    requirement_cmd.run("check", rid, None, None)
    operate_cmd.init(None, "adls-csv", ["SourceUrl=u"], "WS", requirement_ref=rid)
    folder = next((root / catalog.PROJECTS_DIR / catalog.SEMANTIC_MODELS_DIR).iterdir())
    project = project_spec.load(folder)

    state.record(project, "SemanticModel", "CRM", workspace_id="ws", item_id="m1", definition_sha256="abc", deployed_at="2026-01-01T00:00:00Z", refresh_id=None)
    deployed = catalog.inventory(root)["deployed"]
    assert len(deployed) == 1 and deployed[0]["recorded_utc"].endswith("Z")
    assert {k: v for k, v in deployed[0].items() if k != "recorded_utc"} == {
        "project": f"{catalog.PROJECTS_DIR}/{catalog.SEMANTIC_MODELS_DIR}/{folder.name}",
        "type": "SemanticModel",
        "name": "CRM",
        "requirement": rid,
        "workspace_id": "ws",
        "item_id": "m1",
        "deployed_at": "2026-01-01T00:00:00Z",
    }
    state.record(project, "SemanticModel", "CRM", refreshed_at="2026-01-01T00:01:00Z", refresh_id=7, connection_ids=["c1"])
    deployed = catalog.inventory(root)["deployed"]
    assert len(deployed) == 1 and deployed[0]["refreshed_at"] == "2026-01-01T00:01:00Z"
    assert "refresh_id" not in deployed[0] and "connection_ids" not in deployed[0]
    state.record(project, "Report", "CRM", workspace_id="ws", item_id="r1", definition_sha256="def", deployed_at="2026-01-01T00:02:00Z")
    state.record(project, "Report", "CRM", model_id="m1")
    deployed = catalog.inventory(root)["deployed"]
    assert [(e["type"], e["item_id"]) for e in deployed] == [("SemanticModel", "m1"), ("Report", "r1")] and deployed[1]["model_id"] == "m1"
    assert catalog_cmd.status(str(root))["deployed"] == 2
    assert catalog_cmd.report(as_json=True)["state"]["deployed"] == deployed

    solo = tmp_path / "solo"
    operate_cmd.init(str(solo), "adls-csv", ["SourceUrl=u"], "WS")
    state.record(project_spec.load(solo), "SemanticModel", "Solo", workspace_id="ws", item_id="s1", deployed_at="2026-01-01T00:03:00Z")
    beside = location / "other-repo" / "beside"
    operate_cmd.init(str(beside), "adls-csv", ["SourceUrl=u"], "WS")
    state.record(project_spec.load(beside), "SemanticModel", "Beside", workspace_id="ws", item_id="b1", deployed_at="2026-01-01T00:04:00Z")
    assert [e["item_id"] for e in catalog.inventory(root)["deployed"]] == ["m1", "r1"]
    assert state.item(project_spec.load(beside), "SemanticModel", "Beside")["item_id"] == "b1"

    chosen = tmp_path / "chosen"
    operate_cmd.init(str(chosen), None, [], "WS", None, "Pipeline Review", False, "CRM", None, requirement_ref=rid)
    state.record(project_spec.load(chosen), "Report", "Pipeline Review", workspace_id="ws", item_id="r2", deployed_at="2026-01-01T00:05:00Z")
    entry = catalog.inventory(root)["deployed"][-1]
    assert entry["project"] == str(chosen.resolve()) and entry["requirement"] == rid and entry["item_id"] == "r2"

    assert state.forget(project, "ws", "m1") == 2
    assert [e["item_id"] for e in catalog.inventory(root)["deployed"]] == ["r1", "r2"]
    assert state.item(project, "SemanticModel", "CRM") == {} and state.item(project, "Report", "CRM")["item_id"] == "r1"
    assert state.forget(project, "ws", "nope") == 0
    (root / catalog.INVENTORY_FILE).write_text("not json")
    assert catalog.inventory(root) == {"deployed": []}
    state.record(project, "SemanticModel", "CRM", workspace_id="ws", item_id="m2", deployed_at="2026-01-01T00:06:00Z")
    assert [e["item_id"] for e in catalog.inventory(root)["deployed"]] == ["m2"]


def test_a_catalog_model_project_refuses_report_yaml(tmp_path, pointer, monkeypatch):
    from spotultra.core import project as project_spec

    folder = tmp_path / "model-project"
    folder.mkdir()
    (folder / "spotultra.yaml").write_text("name: Shop\nworkspace: WS\nsource: {template: adls-csv, params: {SourceUrl: u}}\nrequirement: r-1\n")
    (folder / "model.yaml").write_text("name: Shop\n")
    assert project_spec.load(folder).requirement == "r-1"
    (folder / "report.yaml").write_text("name: Shop\npages: []\n")
    with pytest.raises(
        ProjectError, match=r"report\.yaml does not belong in a semantic model project.*init --requirement r-1 --model .*--workspace WS.*guide report-project"
    ):
        project_spec.load(folder)
    (folder / "spotultra.yaml").write_text("name: Shop\nworkspace: WS\nsource: {template: adls-csv, params: {SourceUrl: u}}\n")
    with pytest.raises(ProjectError, match=r"report\.yaml does not belong in a semantic model project.*init --requirement <id> --model"):
        project_spec.load(folder)
    (folder / "report.yaml").unlink()
    assert project_spec.load(folder).requirement is None


def test_naming_convention_is_data_the_catalog_holds_and_the_user_edits(location, tmp_path, pointer, monkeypatch):
    from spotultra.commands import check
    from spotultra.core import project as project_spec

    monkeypatch.chdir(tmp_path)
    _fake_fabric(monkeypatch)
    root = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
    assert (
        catalog.naming(root)
        == catalog.naming_default()
        == {"semantic_model": "{name} Semantic Model", "report": "{name} Report", "discovery": "{name} Discovery", "probe": "{name} Probe"}
    )
    folder = root / catalog.PROJECTS_DIR / catalog.SEMANTIC_MODELS_DIR / "33333333-3333-3333-3333-333333333333"
    folder.mkdir()
    (folder / "spotultra.yaml").write_text("name: Sales\nworkspace: WS\nsource: {template: adls-csv, params: {SourceUrl: u}}\n")
    assert naming.governed(folder) == root and naming.item("semantic_model", folder, "Sales") == "Sales Semantic Model"
    assert naming.item("report", folder, "Sales") == "Sales Report" and naming.item("discovery", folder, "Sales") == "Sales Discovery"
    solo = tmp_path / "solo"
    solo.mkdir()
    with pytest.raises(ProjectError, match=r"solo is not in a SpotUltra catalog: a project lives inside the catalog's projects/ tree"):
        naming.item("semantic_model", solo, "Sales")
    beside = location / "beside"
    beside.mkdir()
    with pytest.raises(ProjectError, match="is not in a SpotUltra catalog"):
        naming.item("discovery", beside, "Sales")
    linked = tmp_path / "linked"
    linked.mkdir()
    assert naming.governed(linked, "r-1") == root and naming.item("semantic_model", linked, "Sales", "r-1") == "Sales Semantic Model"

    (folder / "model.yaml").write_text("name: Sales\ntables:\n  T:\n    m: '#table(type table [Id = number], {})'\n    columns: {Id: int64}\n")
    with pytest.raises(
        Exception,
        match=r"model\.yaml: name 'Sales' does not follow the catalog's naming convention "
        r"\(semantic_model: '\{name\} Semantic Model' in .*_settings/naming-conventions\.yaml\); "
        r"expected 'Sales Semantic Model'",
    ):
        check.run(project_spec.load(folder))
    (folder / "model.yaml").write_text("name: Sales Semantic Model\ntables:\n  T:\n    m: '#table(type table [Id = number], {})'\n    columns: {Id: int64}\n")
    assert check.run(project_spec.load(folder))["model"] == "Sales Semantic Model"

    edited = 'semantic_model: "SM - {name}"\nreport: "RPT - {name} ({requirement})"\ndiscovery: "{name} Discovery"\nprobe: "{name} Probe"\n'
    catalog.naming_path(root).write_text(edited)
    assert catalog.naming(root)["semantic_model"] == "SM - {name}"
    assert naming.item("semantic_model", folder, "Sales") == "SM - Sales" and naming.item("report", linked, "Sales", "r-1") == "RPT - Sales (r-1)"
    with pytest.raises(Exception, match="expected 'SM - Sales'"):
        check.run(project_spec.load(folder))
    monkeypatch.setattr("spotultra.service.auth.status", lambda: {"user": None})
    reported = catalog_cmd.report(as_json=True)["state"]["naming"]
    assert reported == {
        "file": str(catalog.naming_path(root)),
        "semantic_model": "SM - {name}",
        "report": "RPT - {name} ({requirement})",
        "discovery": "{name} Discovery",
        "probe": "{name} Probe",
    }
    for bad, message in (
        ("- a list\n", "expected a mapping"),
        ("colour: x\n", "unknown kind 'colour'"),
        ("report: Fixed\n", "must be a text pattern containing {name}"),
        ('semantic_model: "{name} Model"\n', "every kind needs a pattern; missing report, discovery, probe"),
    ):
        catalog.naming_path(root).write_text(bad)
        with pytest.raises(ProjectError, match=message):
            catalog.naming(root)
    catalog.naming_path(root).write_text(edited.replace("SM - {name}", "{name} {nope}"))
    with pytest.raises(ProjectError, match="unknown placeholder"):
        naming.item("semantic_model", folder, "Sales")
    catalog.naming_path(root).unlink()
    with pytest.raises(ProjectError, match=r"naming-conventions\.yaml is missing: the catalog has no naming convention"):
        catalog.naming(root)
    assert "_settings/" in (root / catalog.README_FILE).read_text() and "naming-conventions.yaml" in operate.about()
    catalog.write_settings(root)
    assert catalog.naming(root) == catalog.naming_default()


def test_report_project_in_a_catalog_takes_and_keeps_the_convention_name(location, tmp_path, pointer, monkeypatch):
    from spotultra.commands import check
    from spotultra.core import project as project_spec
    from spotultra.core.model.semantic import Model

    monkeypatch.chdir(tmp_path)
    _fake_fabric(monkeypatch)
    root = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
    folder = root / catalog.PROJECTS_DIR / catalog.INTERACTIVE_REPORTS_DIR / "44444444-4444-4444-4444-444444444444"
    folder.mkdir()
    (folder / "spotultra.yaml").write_text("name: Sales\nworkspace: WS\nmodel: Sales Semantic Model\n")
    (folder / "report.yaml").write_text("name: Sales\npages:\n  - name: Overview\n    visuals:\n      - text: Hello\n        body: Hi\n")
    shape = Model("Sales Semantic Model", [], {})
    with pytest.raises(Exception, match=r"report\.yaml: name 'Sales' does not follow the catalog's naming convention .*expected 'Sales Report'"):
        check.run(project_spec.load(folder), shape)
    (folder / "report.yaml").write_text("pages:\n  - name: Overview\n    visuals:\n      - text: Hello\n        body: Hi\n")
    assert check.run(project_spec.load(folder), shape)["model"] == "Sales Semantic Model"
    assert operate._deployable(project_spec.load(folder)) == [("Report", "Sales Report")]


def test_check_names_the_template_file_and_the_slot_that_resolves_to_nothing(location, tmp_path, pointer, monkeypatch):
    from spotultra.commands import check
    from spotultra.core import project as project_spec
    from spotultra.core.model.semantic import Model

    monkeypatch.chdir(tmp_path)
    _fake_fabric(monkeypatch)
    root = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
    folder = root / catalog.PROJECTS_DIR / catalog.INTERACTIVE_REPORTS_DIR / "44444444-4444-4444-4444-444444444444"
    folder.mkdir()
    (folder / "spotultra.yaml").write_text("name: Sales\nworkspace: WS\nmodel: Sales Semantic Model\n")
    (folder / "report.yaml").write_text("pages:\n  - name: Overview\n    visuals:\n      - text: Hello\n        body: Hi\n")
    shape = Model("Sales Semantic Model", [], {})
    assert check.run(project_spec.load(folder), shape)["report"]["pages"] == 1
    template_file = catalog.report_template_dir(root) / "power-bi-theme.yaml"
    structure = yaml.safe_load(template_file.read_text())
    structure["visualStyles"]["*"]["*"]["title"][0]["fontColor"]["solid"]["color"] = "{{colors.brand}}"
    template_file.write_text(yaml.safe_dump(structure, sort_keys=False))
    with pytest.raises(
        Exception, match=r"power-bi-theme\.yaml: visualStyles\.\*\.\*\.title\[0\]\.fontColor\.solid\.color: slot \{\{colors\.brand\}\} names no theme value"
    ):
        check.run(project_spec.load(folder), shape)
    template_file.write_text(
        yaml.safe_dump(
            yaml.safe_load((catalog.settings_source() / catalog.REPORT_TEMPLATES_DIR / catalog.DEFAULT_TEMPLATE / "power-bi-theme.yaml").read_text()),
            sort_keys=False,
        )
    )
    styles_file = catalog.report_template_dir(root) / "styles.yaml"
    styles = yaml.safe_load(styles_file.read_text())
    styles["card"]["container"]["padding"][0]["properties"]["top"] = "{{layout.nope}}"
    styles_file.write_text(yaml.safe_dump(styles, sort_keys=False))
    with pytest.raises(Exception, match=r"styles\.yaml: card\.container\.padding\[0\]\.properties\.top: slot \{\{layout\.nope\}\} names no theme value"):
        check.run(project_spec.load(folder), shape)
    layout_file = catalog.report_template_dir(root) / "layout.yaml"
    layout_data = yaml.safe_load(layout_file.read_text())
    del layout_data["buttons"]["height"]
    layout_file.write_text(yaml.safe_dump(layout_data))
    with pytest.raises(Exception, match=r"layout\.yaml: `buttons\.height` is missing"):
        check.run(project_spec.load(folder), shape)
    with pytest.raises(Exception, match=r"layout\.yaml: `buttons\.height` is missing"):
        operate.guide(str(folder), "report")
    template_file.unlink()
    with pytest.raises(ProjectError, match=r"power-bi-theme\.yaml is missing: the report template is incomplete"):
        check.run(project_spec.load(folder), shape)


def test_report_settings_are_read_from_the_catalog_not_the_package(location, tmp_path, pointer, monkeypatch):
    from spotultra.core import project as project_spec
    from spotultra.core import settings

    root = Path(catalog_cmd.init(str(location), chosen_by_user=True)["catalog"])
    folder = root / catalog.PROJECTS_DIR / catalog.SEMANTIC_MODELS_DIR / "55555555-5555-5555-5555-555555555555"
    folder.mkdir()
    (folder / "spotultra.yaml").write_text("name: Sales\nworkspace: WS\nsource: {template: adls-csv, params: {SourceUrl: u}}\n")
    shipped = {
        kind: yaml.safe_load((catalog.settings_source() / catalog.REPORT_TEMPLATES_DIR / catalog.DEFAULT_TEMPLATE / f"{kind}.yaml").read_text())
        for kind in catalog.TEMPLATE_FILES
    }
    assert settings.report_template(folder) == {
        **shipped,
        "assets": {},
        "visual_authoring": catalog.read_visual_authoring(root / catalog.SETTINGS_DIR),
    } and set(shipped) == set(catalog.TEMPLATE_FILES)
    template = catalog.report_template_dir(root)
    theme = yaml.safe_load((template / "theme.yaml").read_text())
    theme["colors"]["accent"] = "#ABCDEF"
    (template / "theme.yaml").write_text(yaml.safe_dump(theme))
    (template / "visuals.yaml").write_text(
        (template / "visuals.yaml").read_text() + "sunburst: {visual: sunburstChart, style: chart, roles: {category: Category, values: Y}}\n"
    )
    rules = yaml.safe_load((template / "rules.yaml").read_text())
    rules["card_zero"], rules["grid_cost"], rules["recency"] = (
        {"suffix": " zero", "functions": ["sum"]},
        {"style": "grid", "min_columns": 9, "min_tables": 9},
        {"gap_days": 1},
    )
    (template / "rules.yaml").write_text(yaml.safe_dump(rules))
    read = settings.report_template(folder)
    assert read["theme"]["colors"]["accent"] == "#ABCDEF" and "sunburst" in read["visuals"] and settings.rules(folder)["recency"] == {"gap_days": 1}
    assert shipped["theme"]["colors"]["accent"] != "#ABCDEF" and "sunburst" not in shipped["visuals"]
    monkeypatch.chdir(folder)
    guide = operate.guide(str(folder), "report")
    assert "`sunburst`" in guide and "`sunburst`" in operate.guide(section="report") and "strip holds 2 to 6 figures" in guide
    assert settings.visuals() == read["visuals"]
    del rules["limits"]
    (template / "rules.yaml").write_text(yaml.safe_dump(rules))
    with pytest.raises(Exception, match=r"rules\.yaml: `limits` section is missing"):
        operate.guide(str(folder), "report")
    solo = tmp_path / "solo"
    solo.mkdir()
    with pytest.raises(ProjectError, match="is not in a SpotUltra catalog"):
        settings.report_template(solo)
    (template / "rules.yaml").unlink()
    with pytest.raises(ProjectError, match=r"rules\.yaml is missing: the report template is incomplete"):
        settings.report_template(folder)
    index = template.parent / catalog.REPORT_TEMPLATES_FILE
    index.write_text('{"default": "11111111-1111-1111-1111-111111111111"}\n')
    with pytest.raises(ProjectError, match=r"report-templates\.json: the default report template 11111111-1111-1111-1111-111111111111 has no folder"):
        settings.report_template(folder)
    index.write_text("{}\n")
    with pytest.raises(ProjectError, match=r"report-templates\.json: `default` names no report template"):
        settings.report_template(folder)
    index.write_text("{\n")
    with pytest.raises(ProjectError, match=r"report-templates\.json: invalid JSON"):
        settings.report_template(folder)
    index.unlink()
    with pytest.raises(ProjectError, match=r"report-templates\.json is missing: the catalog names no default report template"):
        settings.report_template(folder)
    assert project_spec.load(folder).name == "Sales"


def test_init_writes_the_logos_and_names_the_default_without_touching_templates(tmp_path, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(tmp_path / "dot"))
    root = Path(catalog.create(tmp_path, "tenant")["catalog"])
    home = catalog.logos_dir(root)
    shipped = catalog.settings_source() / catalog.REPORT_TEMPLATES_DIR / catalog.LOGOS_DIR
    assert home == root / catalog.SETTINGS_DIR / catalog.REPORT_TEMPLATES_DIR / "_logos"
    assert sorted(p.name for p in home.iterdir()) == ["default-logo.json", "spotultra-logo.png"]
    assert json.loads((home / catalog.DEFAULT_LOGO_FILE).read_text()) == {"default": "spotultra-logo"}
    assert catalog.default_logo(root) == home / "spotultra-logo.png"
    assert catalog.default_logo(root).read_bytes() == (shipped / "spotultra-logo.png").read_bytes()
    with Image.open(catalog.default_logo(root)) as image:
        assert image.format == "PNG" and min(image.size) > 0
    assert catalog.logos(root) == [{"logo": "spotultra-logo", "file": "spotultra-logo.png", "default": True}]
    assert [t["name"] for t in catalog.report_templates(root)] == [catalog.DEFAULT_TEMPLATE]
    assert catalog.read_assets(catalog.report_template_dir(root)) == {}
    catalog.default_logo(root).unlink()
    with pytest.raises(ProjectError, match="default logo 'spotultra-logo' is not in"):
        catalog.default_logo(root)


def test_logo_adds_lists_and_changes_the_default_and_leaves_templates_alone(tmp_path, monkeypatch):
    from spotultra.commands import report_template

    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(tmp_path / "dot"))
    monkeypatch.delenv("SPOTULTRA_CATALOG", raising=False)
    root = Path(catalog.create(tmp_path, "tenant")["catalog"])
    monkeypatch.chdir(root)
    report_template.run("new", None, name="House")
    picture = tmp_path / "contoso.png"
    Image.new("RGBA", (40, 10), "#123456").save(picture)
    added = report_template.run("logo", None, file=str(picture))
    assert added["logo"] == "contoso" and added["file"] == "contoso.png" and "contoso --default" in added["next"]
    assert report_template.run("logo", None) == [
        {"logo": "contoso", "file": "contoso.png", "default": False},
        {"logo": "spotultra-logo", "file": "spotultra-logo.png", "default": True},
    ]
    with pytest.raises(ProjectError, match="already holds a logo called contoso"):
        report_template.run("logo", None, file=str(picture))
    assert report_template.run("logo", "house-mark", file=str(picture))["file"] == "house-mark.png"
    with pytest.raises(ProjectError, match="a logo is an image"):
        report_template.run("logo", None, file=str(tmp_path / "dot" / "catalog.json"))
    with pytest.raises(ProjectError, match="no logo is called 'missing'"):
        report_template.run("logo", "missing", default=True)
    with pytest.raises(ProjectError, match="--default names the logo"):
        report_template.run("logo", None, default=True)
    with pytest.raises(ProjectError, match="takes `--file <image>`"):
        report_template.run("logo", "contoso")
    with pytest.raises(ProjectError, match="--logo gives one of the catalog's logos to a template made from an example"):
        report_template.run("new", None, name="Other", logo_name="contoso")
    assert report_template.run("logo", "contoso", default=True) == {"default": "contoso"}
    assert json.loads((catalog.logos_dir(root) / catalog.DEFAULT_LOGO_FILE).read_text()) == {"default": "contoso"}
    assert catalog.default_logo(root).name == "contoso.png" and catalog.logo(root, "house-mark").name == "house-mark.png"
    for t in catalog.report_templates(root):
        assert catalog.read_assets(root / catalog.SETTINGS_DIR / catalog.REPORT_TEMPLATES_DIR / t["report_template"]) == {}
