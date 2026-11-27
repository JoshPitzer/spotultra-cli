import json
import uuid
from pathlib import Path

import pytest
import yaml
from catalog_test_support import BOUND_MODEL, WORKSPACE, install_data_folder, make_project
from exchange_test_support import Tenant, drive, replay
from PIL import Image

from spotultra import config
from spotultra.cli import app
from spotultra.cli import parser as cli_parser
from spotultra.cli import reference as cli_reference
from spotultra.commands.develop import guide as guide_cmd
from spotultra.commands.develop.init import command as init_cmd
from spotultra.commands.setup import about as about_cmd
from spotultra.commands.setup import capabilities
from spotultra.commands.setup.catalog import command as catalog_cmd
from spotultra.commands.setup.catalog import inventory as catalog_state
from spotultra.commands.setup.catalog import planning as catalog_planning
from spotultra.commands.setup.catalog import presentation as catalog_presentation
from spotultra.commands.shared import state
from spotultra.commands.shared.session import opening
from spotultra.core import connection, naming
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import inventory as catalog_inventory
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import logos as catalog_logos
from spotultra.core.catalog import naming as catalog_naming
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.errors import ProjectError

MODEL_ITEM = "00000000-0000-4000-8000-0000000000b1"
DISCOVERY_ITEM = "00000000-0000-4000-8000-0000000000b2"
REPORT_ITEM = "00000000-0000-4000-8000-0000000000b3"
LATER_MODEL_ITEM = "00000000-0000-4000-8000-0000000000b4"
CONNECTION = "11111111-1111-4111-8111-111111111111"
SOURCE = "source: {template: adls-csv, params: {SourceUrl: u}}\n"


def _catalog_name() -> str:
    return str(config.section(catalog_layout.MCP_SECTION)[catalog_layout.CATALOG_KEY])


@pytest.fixture
def data(tmp_path, monkeypatch):
    return install_data_folder(tmp_path, monkeypatch)


def test_init_creates_the_catalog_inside_the_data_folder_beside_siblings(data):
    (data / "downloads").mkdir()
    (data / "notes.txt").write_text("sibling")
    result = catalog_cmd.init()
    root = Path(result["catalog"])
    assert root == data.resolve() / _catalog_name() and root == catalog_roots.catalog_root()
    assert sorted(p.name for p in data.iterdir()) == sorted(["downloads", "notes.txt", "tenant.json", _catalog_name()])
    assert (data / "notes.txt").read_text() == "sibling" and list((data / "downloads").iterdir()) == []
    assert sorted(p.name for p in root.iterdir()) == sorted(
        [
            catalog_layout.DATA_SOURCES_DIR,
            catalog_layout.REQUIREMENTS_DIR,
            catalog_layout.PROJECTS_DIR,
            catalog_layout.SCAFFOLD_FILE,
            catalog_layout.INVENTORY_FILE,
            catalog_layout.README_FILE,
            catalog_layout.SETTINGS_DIR,
            catalog_layout.PROFILING_DIR,
        ]
    )
    assert catalog_naming.naming_path(root).read_text() == (catalog_packaged.settings_source() / catalog_layout.NAMING_FILE).read_text()
    templates = root / catalog_layout.SETTINGS_DIR / catalog_layout.REPORT_TEMPLATES_DIR
    index = json.loads((templates / catalog_layout.REPORT_TEMPLATES_FILE).read_text())
    template = catalog_records.report_template_dir(root)
    assert set(index) == {"default"} and template == templates / index["default"] and uuid.UUID(template.name)
    assert sorted(p.name for p in templates.iterdir()) == sorted(
        [catalog_layout.REPORT_TEMPLATES_FILE, catalog_layout.PALETTE_BASELINE_FILE, catalog_layout.LOGOS_DIR, template.name]
    )
    theme = yaml.safe_load((template / "theme.yaml").read_text())
    assert yaml.safe_load((templates / catalog_layout.PALETTE_BASELINE_FILE).read_text()) == {"primary": theme["data_colors"][0], "colors": theme["colors"]}
    shipped = catalog_packaged.settings_source() / catalog_layout.REPORT_TEMPLATES_DIR / catalog_layout.DEFAULT_TEMPLATE
    for kind in catalog_layout.TEMPLATE_FILES:
        if kind != catalog_layout.VISUALS_KIND:
            assert (template / f"{kind}.yaml").read_bytes() == (shipped / f"{kind}.yaml").read_bytes()
    preview = catalog_packaged.settings_source() / catalog_layout.PREVIEW_DIR / catalog_layout.VISUAL_CATALOG_FILE
    assert yaml.safe_load((template / "visuals.yaml").read_text()) == yaml.safe_load(preview.read_text())["vocabulary"]
    record = json.loads((template / catalog_layout.TEMPLATE_RECORD).read_text())
    assert set(record) == {"report_template", "name", "created_utc", "modified_utc"}
    assert record["report_template"] == template.name and record["name"] == catalog_layout.DEFAULT_TEMPLATE
    assert record["created_utc"] == record["modified_utc"] and record["created_utc"].endswith("Z")
    assert sorted(p.name for p in template.iterdir()) == sorted(
        [catalog_layout.TEMPLATE_RECORD, catalog_layout.ASSETS_DIR, *(f"{kind}.yaml" for kind in catalog_layout.TEMPLATE_FILES)]
    )
    assert (template / catalog_layout.ASSETS_DIR).is_dir() and not any((template / catalog_layout.ASSETS_DIR).iterdir())
    assert (root / catalog_layout.SETTINGS_DIR / catalog_layout.SETTINGS_README).read_text().startswith("# SpotUltra catalog settings")
    assert sorted(p.name for p in (root / catalog_layout.SETTINGS_DIR).iterdir()) == sorted(
        [
            catalog_layout.SETTINGS_README,
            catalog_layout.NAMING_FILE,
            catalog_layout.DISCOVERY_FILE,
            "preview",
            catalog_layout.REPORT_TEMPLATES_DIR,
            Path(catalog_layout.VISUAL_AUTHORING_FILE).parts[0],
        ]
    )
    assert sorted(p.name for p in (root / catalog_layout.DATA_SOURCES_DIR).iterdir()) == sorted([catalog_layout.CONNECTIONS_DIR, catalog_layout.MAPPING_FILE])
    assert sorted(p.name for p in (root / catalog_layout.PROJECTS_DIR).iterdir()) == sorted(
        [catalog_layout.SEMANTIC_MODELS_DIR, catalog_layout.INTERACTIVE_REPORTS_DIR]
    )
    assert list((root / catalog_layout.REQUIREMENTS_DIR).iterdir()) == []
    scaffold = json.loads((root / catalog_layout.SCAFFOLD_FILE).read_text())
    assert set(scaffold) == {"scaffold_version", "created_utc"}
    assert scaffold["scaffold_version"] == catalog_layout.SCAFFOLD_VERSION and scaffold["created_utc"].endswith("Z")
    assert json.loads((root / catalog_layout.INVENTORY_FILE).read_text()) == {"deployed": []}
    assert json.loads((root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.MAPPING_FILE).read_text()) == {}
    assert (root / catalog_layout.README_FILE).read_text() == catalog_roots.readme() and catalog_roots.readme().startswith("# SpotUltra")
    assert "spotultra catalog status" in result["next"] and "guide" not in result["next"]


def test_init_refuses_a_missing_catalog_folder_and_a_busy_catalog_folder(tmp_path, monkeypatch):
    with pytest.raises(ProjectError, match="not set up"):
        catalog_cmd.init()
    install_data_folder(tmp_path / "bare", monkeypatch, catalog=False)
    with pytest.raises(ProjectError, match=f"not set up: .*has no `{_catalog_name()}` folder"):
        catalog_cmd.init()
    assert not (tmp_path / "bare" / "spotultra-data" / _catalog_name()).exists()
    busy = install_data_folder(tmp_path / "busy", monkeypatch)
    (busy / _catalog_name() / "x.txt").write_text("x")
    with pytest.raises(ProjectError, match="exists and is not empty"):
        catalog_cmd.init()
    install_data_folder(tmp_path / "home", monkeypatch)
    root = Path(catalog_cmd.init()["catalog"])
    assert catalog_cmd.init()["added"] == []
    before = catalog_records.report_template_dir(root)
    rewritten = catalog_cmd.init(force=True)
    assert rewritten["scaffold_version"] == catalog_layout.SCAFFOLD_VERSION and Path(rewritten["catalog"]) == root
    templates = root / catalog_layout.SETTINGS_DIR / catalog_layout.REPORT_TEMPLATES_DIR
    assert catalog_records.report_template_dir(root) == before
    assert sorted(p.name for p in templates.iterdir()) == sorted(
        [catalog_layout.REPORT_TEMPLATES_FILE, catalog_layout.PALETTE_BASELINE_FILE, catalog_layout.LOGOS_DIR, before.name]
    )


def _recorded(root: Path) -> dict:
    shipped = (catalog_layout.SCAFFOLD_FILE, catalog_layout.README_FILE, catalog_layout.SETTINGS_DIR)
    profiling = root / catalog_layout.PROFILING_DIR
    kept = [profiling / catalog_layout.README_FILE, profiling / catalog_layout.PROFILING_SHIPPED_DIR]
    return {
        p.relative_to(root): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and p.relative_to(root).parts[0] not in shipped and not any(k == p or k in p.parents for k in kept)
    }


def test_init_with_force_never_rewrites_what_the_catalog_has_recorded(data):
    from spotultra.commands.requirements import datasource as datasource_cmd
    from spotultra.core import requirement

    root = Path(catalog_cmd.init()["catalog"])
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    connection.store(root, {"id": CONNECTION, "connectionDetails": {"type": "SQL", "path": "s;d"}}, crm, "tenant")
    requirement.create(root, "Sales", [crm])
    catalog_inventory.record_deployment(root, "p", "semantic_model", "Sales", {"workspace_id": WORKSPACE, "item_id": MODEL_ITEM})
    (root / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR / "p").mkdir()
    (root / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR / "p" / "project.json").write_text('{"a": 1}\n')
    profiling = root / catalog_layout.PROFILING_DIR
    (profiling / catalog_layout.PROFILING_USER_DIR / "mine.json").write_text('{"b": 2}\n')
    (profiling / ".spotultra").mkdir()
    (profiling / ".spotultra" / "state.json").write_text('{"c": 3}\n')
    logos = catalog_logos.logos_dir(root)
    (logos / "mine.png").write_bytes(next(p for p in logos.iterdir() if p.suffix == ".png").read_bytes())
    (logos / catalog_layout.DEFAULT_LOGO_FILE).write_text('{"default": "mine"}\n')
    created = json.loads((root / catalog_layout.SCAFFOLD_FILE).read_text())["created_utc"]
    before = _recorded(root)
    assert json.loads((root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.MAPPING_FILE).read_text())[crm]["connections"]
    assert json.loads((root / catalog_layout.INVENTORY_FILE).read_text())["deployed"]
    catalog_cmd.init(force=True)
    assert _recorded(root) == before and json.loads((root / catalog_layout.SCAFFOLD_FILE).read_text())["created_utc"] == created
    assert json.loads((logos / catalog_layout.DEFAULT_LOGO_FILE).read_text()) == {"default": "mine"}
    assert catalog_cmd.init()["added"] == [] and _recorded(root) == before


def test_init_in_an_existing_catalog_adds_only_what_it_lacks(data):
    root = Path(catalog_cmd.init()["catalog"])
    settings = root / catalog_layout.SETTINGS_DIR
    discovery, naming_file = settings / catalog_layout.DISCOVERY_FILE, settings / catalog_layout.NAMING_FILE
    held = yaml.safe_load(discovery.read_text())
    del held["profiling"]["options"]["approx_rsd"]
    held["profiling"]["budget"]["memory_share"] = 0.25
    held["profiling"]["options"]["retired"] = 1
    discovery.write_text(yaml.safe_dump(held))
    names = yaml.safe_load(naming_file.read_text())
    del names["profiling_notebook"]
    names["report"] = "R - {name}"
    naming_file.write_text(yaml.safe_dump(names))
    with pytest.raises(ProjectError, match=r"missing:\nprofiling_notebook\n`spotultra catalog init` adds"):
        catalog_naming.naming(root)
    (settings / catalog_layout.README_FILE).unlink()
    profiling = root / catalog_layout.PROFILING_DIR
    shipped = profiling / catalog_layout.PROFILING_SHIPPED_DIR
    manifest, guide = shipped / catalog_layout.PROFILING_MANIFEST, profiling / catalog_layout.README_FILE
    expected = {p: p.read_bytes() for p in (manifest, guide, root / catalog_layout.README_FILE)}
    manifest.write_text('{"connectors": {}}')
    guide.write_text("older")
    (root / catalog_layout.README_FILE).write_text("older")
    (shipped / "retired.json").write_text("{}")
    done = catalog_cmd.init()
    added = done["added"]
    assert added == [str(settings / catalog_layout.README_FILE), f"{discovery}: profiling.options.approx_rsd", f"{naming_file}: profiling_notebook"]
    assert sorted(done["refreshed"]) == sorted(str(p) for p in (manifest, guide, root / catalog_layout.README_FILE, shipped / "retired.json"))
    assert {p: p.read_bytes() for p in expected} == expected and not (shipped / "retired.json").exists()
    now = yaml.safe_load(discovery.read_text())
    assert now["profiling"]["budget"]["memory_share"] == 0.25 and now["profiling"]["options"]["retired"] == 1 and "approx_rsd" in now["profiling"]["options"]
    assert catalog_naming.naming(root)["report"] == "R - {name}" and catalog_naming.naming(root)["profiling_notebook"]
    assert catalog_cmd.init()["added"] == [] and catalog_cmd.init()["refreshed"] == []


def test_status_counts_folders_and_reports_missing_ones(data):
    root = Path(catalog_cmd.init()["catalog"])
    (root / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR / "77d64341-dc47-4f84-a519-d8579cff221e").mkdir()
    (root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR / "7d772092-f97d-4172-8457-3b8836190858").mkdir()
    (root / catalog_layout.DATA_SOURCES_DIR / catalog_layout.CONNECTIONS_DIR / "2cd8203e-f35f-474f-9e35-9f788b6ae031").mkdir()
    status = catalog_cmd.status()
    assert status["counts"] == {
        f"{catalog_layout.DATA_SOURCES_DIR}/{catalog_layout.CONNECTIONS_DIR}": 2,
        catalog_layout.DATA_SOURCES_DIR: 0,
        catalog_layout.REQUIREMENTS_DIR: 0,
        f"{catalog_layout.PROJECTS_DIR}/{catalog_layout.SEMANTIC_MODELS_DIR}": 1,
        f"{catalog_layout.PROJECTS_DIR}/{catalog_layout.INTERACTIVE_REPORTS_DIR}": 0,
    }
    assert status["deployed"] == 0 and status["scaffold_version"] == status["current_version"] and status["catalog"] == str(root)
    assert "workspace" not in status and "workflow" not in status and "tenant_id" not in status
    (root / catalog_layout.REQUIREMENTS_DIR).rmdir()
    assert catalog_cmd.status()["missing"] == [catalog_layout.REQUIREMENTS_DIR]
    (root / catalog_layout.SCAFFOLD_FILE).write_text("{}")
    with pytest.raises(ProjectError, match="scaffold_version"):
        catalog_cmd.status()


def test_cli_run_routes_init_and_status(data):
    created = catalog_cmd.run("init", False)
    assert Path(created["catalog"]) == data.resolve() / _catalog_name()
    assert catalog_cmd.run("status", False)["catalog"] == created["catalog"]


def test_cli_parses_catalog_commands():
    args = cli_parser.build().parse_args(["catalog", "init", "--force"])
    assert (args.action, args.force) == ("init", True)
    assert not hasattr(args, "workspace") and not hasattr(args, "workflow") and not hasattr(args, "path")
    for words in (
        ["catalog", "init", "/tmp/x"],
        ["catalog", "init", "--chosen-by-user", "/tmp/x"],
        ["catalog", "init", "--tenant", "00000000-0000-4000-8000-0000000000cc"],
        ["catalog", "status", "/tmp/x"],
    ):
        with pytest.raises(SystemExit):
            cli_parser.build().parse_args(words)
    args = cli_parser.build().parse_args(["catalog", "status"])
    assert args.action == "status"
    assert cli_parser.build().parse_args(["catalog"]).action is None
    with pytest.raises(SystemExit):
        cli_parser.build().parse_args(["home"])
    reference = cli_reference.text()
    assert "spotultra catalog" not in reference


def test_front_door_texts_are_separate_from_the_guide():
    about, steps, guide = about_cmd.run(), catalog_presentation.steps(), guide_cmd.run(reference=cli_reference.text())
    assert about.startswith("# SpotUltra") and "SpotUltra catalog" in about and about == catalog_roots.readme() and "home" not in about.lower()
    description = cli_parser.build().description
    assert "spotultra catalog init" in description and "--chosen-by-user" not in description
    assert steps.startswith("# Catalog") and "spotultra catalog status" in steps and "spotultra catalog init" not in steps
    first = catalog_presentation.next_texts()["no_catalog"]
    assert "`spotultra catalog init`" in first and "--chosen-by-user" not in first and f"`{_catalog_name()}` folder" in first
    assert "spotultra auth" not in steps and "spotultra connections" not in steps and "spotultra init" not in steps
    for text in (steps, description):
        assert "own terminal" not in text and "have the user run" not in text.lower() and "for the agent" not in text.lower()
    assert "spotultra about" not in guide and "`spotultra catalog` first" in guide and "spotultra auth status" not in guide
    for name in ("about", "catalog"):
        assert cli_parser.build().parse_args([name]).command == name
    with pytest.raises(SystemExit):
        cli_parser.build().parse_args(["setup"])


@pytest.mark.parametrize("arguments", [[], ["--json"]])
def test_bare_spotultra_prints_the_top_level_alone_without_running_catalog(capsys, monkeypatch, arguments):
    monkeypatch.setattr(catalog_cmd, "report", lambda *a: pytest.fail("the top level must not start the catalog report"))
    monkeypatch.setattr("spotultra.core.catalog.roots.data_folder", lambda *a: pytest.fail("the top level must print before a catalog is resolved"))
    app.main(arguments)
    out = capsys.readouterr().out
    top = capabilities.run()
    if arguments:
        assert json.loads(out) == top
    assert all(category["title"] in out and category["does"] in out for category in top["categories"])
    assert "spotultra capabilities <category>" in out
    assert "usage:" not in out and "report-template" not in out and "from-image" not in out


def test_catalog_readme_describes_the_scaffold_it_creates(data):
    root = Path(catalog_cmd.init()["catalog"])
    text = (root / catalog_layout.README_FILE).read_text()
    for name in (
        f"`{_catalog_name()}` folder",
        catalog_layout.SCAFFOLD_FILE,
        catalog_layout.INVENTORY_FILE,
        f"{catalog_layout.DATA_SOURCES_DIR}/",
        catalog_layout.MAPPING_FILE,
        "<data-source-id>/",
        "data-source.json",
        f"{catalog_layout.CONNECTIONS_DIR}/",
        f"{catalog_layout.REQUIREMENTS_DIR}/",
        f"{catalog_layout.PROJECTS_DIR}/",
        f"{catalog_layout.SEMANTIC_MODELS_DIR}/",
        f"{catalog_layout.INTERACTIVE_REPORTS_DIR}/",
        f"{catalog_layout.PROFILING_DIR}/",
        f"{catalog_layout.PROFILING_SHIPPED_DIR}/",
        f"{catalog_layout.PROFILING_USER_DIR}/",
    ):
        assert name in text
    assert "the catalog: scaffold_version, created_utc\n" in text
    assert "extracted" not in text and "requirement.json" in text
    assert (
        "extracted" not in catalog_presentation.next_texts()["no_source_documentation"]
        and 'data-source add "<name>"' in catalog_presentation.next_texts()["no_source_documentation"]
    )


def test_catalog_report_states_where_things_stand_and_picks_the_next_step(tmp_path, monkeypatch, capsys):
    from spotultra.commands.requirements import datasource as datasource_cmd
    from spotultra.commands.requirements import requirement as requirement_cmd

    with pytest.raises(ProjectError, match="not set up"):
        catalog_presentation.report()
    data = install_data_folder(tmp_path, monkeypatch)
    text = catalog_presentation.report()
    assert (
        text.startswith("# Catalog")
        and "## State" in text
        and "catalog: null" in text
        and text.rstrip().endswith(catalog_presentation.next_texts()["no_catalog"])
    )
    root = Path(catalog_cmd.init()["catalog"])
    tenant = Tenant(data)
    report = catalog_presentation.report(as_json=True)
    assert (
        report["state"]["catalog"] == str(root)
        and report["state"]["requirements"] == []
        and report["next"] == catalog_presentation.next_texts()["no_requirement"]
    )
    assert "signed_in" not in report["state"] and "sign_in_problem" not in report["state"]

    assert "requirement new --name" in report["next"]
    rid = requirement_cmd.run("new", None, None, None, "Pipeline View")["requirement"]
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    report = catalog_presentation.report(as_json=True)
    assert report["next"].startswith(f"requirement {rid} holds nothing yet") and f"requirement add {rid}" in report["next"]
    requirement_cmd.run("add", rid, None, "We need pipeline by stage from the CRM.")
    report = catalog_presentation.report(as_json=True)
    assert report["state"]["requirements"][0]["requirement"] == rid and report["state"]["requirements"][0]["data_sources"] == []
    assert report["state"]["requirements"][0]["name"] == "Pipeline View"
    assert (
        report["next"].startswith(f"requirement {rid} (Pipeline View)")
        and "names no data source yet" in report["next"]
        and "next_project" not in report["state"]
    )
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    assert "names no data source yet" in catalog_presentation.report(as_json=True)["next"]
    assert f"requirement set {rid} --data-source" in catalog_presentation.report(as_json=True)["next"]
    requirement_cmd.run("set", rid, None, None, None, [crm])
    report = catalog_presentation.report(as_json=True)
    assert report["state"]["requirements"][0]["data_sources"] == [
        {"data_source": crm, "name": "Halverson CRM", "connections": [], "no_connection": False, "documents": 0}
    ]
    assert "records no connection that reaches it" in report["next"] and 'connection add <connection-guid> --data-source "Halverson CRM"' in report["next"]

    tenant.connections = [
        {
            "id": CONNECTION,
            "displayName": "HF-CRM",
            "connectivityType": "ShareableCloud",
            "connectionDetails": {"type": "SQL", "path": "server.database.windows.net,1433;CRM"},
        }
    ]
    code, _, _ = drive(["connection", "add", CONNECTION, "--data-source", "Halverson CRM"], tenant, capsys)
    assert code == 0
    report = catalog_presentation.report(as_json=True)
    assert report["state"]["requirements"][0]["data_sources"][0]["connections"] == [{"connection": CONNECTION, "profile": False}]
    assert "none is profiled yet" in report["next"] and f"reached by connection(s) {CONNECTION}" in report["next"] and "connection discover" in report["next"]
    (connection.home(root, CONNECTION) / "profile.md").write_text("# Source profile\n")
    report = catalog_presentation.report(as_json=True)
    assert report["state"]["connections"][0]["profile"] == {"profiled_utc": None}
    assert (
        "What the profile cannot give is meaning" in report["next"]
        and "do not ask the user for a data dictionary" in report["next"]
        and "next_project" not in report["state"]
    )
    datasource_cmd.run("add", "Halverson CRM", None, None, None, None, None, "The CRM holds accounts, opportunities and activities.")
    report = catalog_presentation.report(as_json=True)
    assert "is documented and has no project" in report["next"] and f"--requirement {rid}" in report["next"]
    assert "source from its profiled connection's saved profile" in report["next"] and "--source-file NAME=<file>" in report["next"]
    assert report["state"]["next_project"] == {"requirement": rid, "name": "Pipeline View", "kind": catalog_layout.SEMANTIC_MODELS_DIR}

    init_cmd.run(None, True, "adls-csv", ["SourceUrl=https://lake/silver/crm"], WORKSPACE, requirement_ref=rid)
    report = catalog_presentation.report(as_json=True)
    registered = report["state"]["requirements"][0]["projects"][catalog_layout.SEMANTIC_MODELS_DIR]
    assert (
        len(registered) == 1
        and registered[0]["built"] is False
        and Path(registered[0]["folder"]).parent == root / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR
    )
    folder = Path(registered[0]["folder"])
    assert report["next"].startswith(f"project {folder} of requirement {rid}") and "Do not build it yourself" in report["next"]
    assert report["state"]["build"] == {"project": str(folder), "requirement": rid} and "unregistered_projects" not in report["state"]
    assert registered[0]["evidence"] == str(folder / "evidence") and f"its evidence in {registered[0]['evidence']}" in report["next"]
    brief = report["brief"]
    assert (
        brief.startswith("# Build brief")
        and str(folder) in brief
        and f"{home}/raw/" in brief
        and f"`{root / catalog_layout.DATA_SOURCES_DIR / crm}`" in brief
        and "{" not in brief
    )
    assert "spotultra guide -p" in brief and "Do not set a refresh schedule" in brief and f"`{connection.home(root, CONNECTION) / 'profile.md'}`" in brief
    text = catalog_presentation.report()
    assert text.rstrip().endswith(brief.rstrip()) and "## Brief" in text
    catalog_state.evidence(folder).mkdir(parents=True)
    model_project = opening.open_project(folder)
    state.record(model_project, "semantic_model", name="Pipeline Model", workspace_id=WORKSPACE, item_id=MODEL_ITEM)
    state.record(model_project, "discovery", name="X Discovery", workspace_id=WORKSPACE, item_id=DISCOVERY_ITEM)
    report = catalog_presentation.report(as_json=True)
    assert report["next"].startswith(
        f'the semantic model of requirement {rid} (Pipeline View) is built and deployed as "Pipeline Model" (dataset {MODEL_ITEM}) in workspace {WORKSPACE}'
    )
    assert (
        f"spotultra init --requirement {rid} --model {MODEL_ITEM} --workspace {WORKSPACE}" in report["next"]
        and "Never put report.yaml in the model project" in report["next"]
    )
    assert report["state"]["next_project"] == {
        "requirement": rid,
        "name": "Pipeline View",
        "kind": catalog_layout.INTERACTIVE_REPORTS_DIR,
        "model": MODEL_ITEM,
        "workspace": WORKSPACE,
        "model_name": "Pipeline Model",
    }
    assert "brief" not in report and "build" not in report["state"]
    text = init_cmd.run(None, True, None, [], WORKSPACE, model=MODEL_ITEM, requirement_ref=rid)
    report = catalog_presentation.report(as_json=True)
    reports = report["state"]["requirements"][0]["projects"][catalog_layout.INTERACTIVE_REPORTS_DIR]
    assert (
        len(reports) == 1
        and reports[0]["built"] is False
        and Path(reports[0]["folder"]).parent == root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR
    )
    report_folder = Path(reports[0]["folder"])
    assert str(report_folder) in text and yaml.safe_load((report_folder / "spotultra.yaml").read_text())["model_project"] == folder.name
    assert report["next"].startswith(f"project {report_folder} of requirement {rid}") and report["state"]["build"]["project"] == str(report_folder)
    brief = report["brief"]
    assert (
        brief.startswith("# Build brief: interactive report")
        and f"`{MODEL_ITEM}` in workspace `{WORKSPACE}`" in brief
        and str(report_folder) in brief
        and "{" not in brief
    )
    assert "spotultra dictionary" in brief and "Nothing here builds, deploys or refreshes the model" in brief
    catalog_state.evidence(report_folder).mkdir(parents=True)
    report = catalog_presentation.report(as_json=True)
    assert report["next"] == catalog_presentation.next_texts()["built"] and "brief" not in report and "build" not in report["state"]
    (root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR / "22222222-2222-2222-2222-222222222222").mkdir()
    report = catalog_presentation.report(as_json=True)
    assert report["state"]["unregistered_projects"] == [
        str(root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR / "22222222-2222-2222-2222-222222222222")
    ]
    assert report["next"] == catalog_presentation.next_texts()["built"]
    assert set(catalog_presentation.next_texts()) == {
        "no_catalog",
        "no_requirement",
        "no_raw",
        "no_data_source",
        "no_report_project",
        "no_connection",
        "no_profile",
        "no_source_documentation",
        "no_project",
        "build",
        "built",
    }


def test_a_source_without_a_connection_is_asked_neither_a_connection_nor_a_profile(data, capsys):
    from spotultra.commands.requirements import datasource as datasource_cmd
    from spotultra.commands.requirements import requirement as requirement_cmd
    from spotultra.core.catalog import mapping as catalog_mapping

    root = Path(catalog_cmd.init()["catalog"])
    tenant = Tenant(data)
    rid = requirement_cmd.run("new", None, None, None, "Pipeline Targets")["requirement"]
    requirement_cmd.run("add", rid, None, "Pipeline against the targets we enter by hand.")
    targets = datasource_cmd.run("new", None, "Sales targets", "static", None, None, None, None, True)["data_source"]
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    assert catalog_mapping.mapping(root)[targets] == {"name": "Sales targets", "connections": {}, "no_connection": True}
    assert catalog_mapping.mapping(root)[crm] == {"name": "Halverson CRM", "connections": {}}
    requirement_cmd.run("set", rid, None, None, None, [targets, crm])
    found = catalog_state.state()
    assert {d["name"]: d["no_connection"] for d in found["requirements"][0]["data_sources"]} == {"Sales targets": True, "Halverson CRM": False}
    assert catalog_planning.plan(found) == ("no_connection", {"requirement": rid, "title": "Pipeline Targets", "data_source": "Halverson CRM"})
    assert "Sales targets" not in catalog_presentation.report(as_json=True)["next"]

    tenant.connections = [
        {
            "id": CONNECTION,
            "displayName": "HF-CRM",
            "connectivityType": "ShareableCloud",
            "connectionDetails": {"type": "SQL", "path": "server.database.windows.net,1433;CRM"},
        }
    ]
    code, _, _ = drive(["connection", "add", CONNECTION, "--data-source", "Halverson CRM"], tenant, capsys)
    assert code == 0
    assert catalog_planning.plan(catalog_state.state()) == (
        "no_profile",
        {"requirement": rid, "title": "Pipeline Targets", "data_source": "Halverson CRM", "connections": CONNECTION},
    )
    assert catalog_mapping.mapping(root)[targets]["no_connection"] is True
    (connection.home(root, CONNECTION) / "profile.md").write_text("# Source profile\n")
    key, context = catalog_planning.plan(catalog_state.state())
    assert key == "no_source_documentation" and context["undocumented"] == "Sales targets, Halverson CRM"


def test_init_with_a_requirement_lives_in_the_catalog_and_is_registered(data, tmp_path):
    from spotultra.commands.requirements import datasource as datasource_cmd
    from spotultra.commands.requirements import requirement as requirement_cmd
    from spotultra.core import project as project_spec
    from spotultra.core import requirement as requirement_core

    root = Path(catalog_cmd.init()["catalog"])
    rid = requirement_cmd.run("new", None, None, None, "CRM Sales Analytics")["requirement"]
    doc = tmp_path / "br.md"
    doc.write_text("# CRM Sales Analytics Business Requirements Document\n\nPipeline by stage.\n")
    requirement_cmd.run("add", rid, str(doc), None)
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    with pytest.raises(ProjectError, match=f"names no data source: run `spotultra requirement set {rid} --data-source"):
        init_cmd.run(None, True, "adls-csv", ["SourceUrl=u"], WORKSPACE, requirement_ref=rid)
    assert list((root / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR).iterdir()) == []
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    requirement_cmd.run("set", rid, None, None, None, ["CRM"])

    text = init_cmd.run(None, True, "adls-csv", ["SourceUrl=u"], WORKSPACE, requirement_ref=rid[:8])
    projects = requirement_core.projects_of(home)
    assert len(projects[catalog_layout.SEMANTIC_MODELS_DIR]) == 1 and projects[catalog_layout.INTERACTIVE_REPORTS_DIR] == []
    folder = root / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR / projects[catalog_layout.SEMANTIC_MODELS_DIR][0]
    settings = yaml.safe_load((folder / project_spec.PROJECT_FILE).read_text())
    assert (
        settings["project"] == folder.name
        and settings["name"] == "CRM Sales Analytics"
        and settings["requirement"] == rid
        and settings["data_sources"] == [crm]
        and settings["source"]["template"] == "adls-csv"
    )
    assert opening.open_project(folder).name == "CRM Sales Analytics"
    assert f"requirement: {rid} (CRM Sales Analytics); registered in {home / requirement_core.PROJECTS_FILE}; data sources:\nHalverson CRM" in text

    init_cmd.run(str(tmp_path / "chosen"), False, None, [], WORKSPACE, name="Pipeline Review", model=MODEL_ITEM, requirement_ref="CRM Sales Analytics")
    elsewhere = tmp_path / "chosen" / "interactive-reports" / "Pipeline Review"
    written = yaml.safe_load((elsewhere / project_spec.PROJECT_FILE).read_text())
    assert uuid.UUID(written["project"]) and written == {
        "project": written["project"],
        "name": "Pipeline Review",
        "workspace": WORKSPACE,
        "model": MODEL_ITEM,
        "requirement": rid,
    }
    assert requirement_core.projects_of(home)[catalog_layout.INTERACTIVE_REPORTS_DIR] == [written["project"]]
    assert "unregistered_projects" not in catalog_state.state()
    assert opening.open_project(elsewhere).home == root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR / written["project"]
    with pytest.raises(ProjectError, match="no requirement is 'nope'"):
        init_cmd.run(None, True, "adls-csv", ["SourceUrl=u"], WORKSPACE, requirement_ref="nope")
    standalone = init_cmd.run(str(tmp_path / "solo"), False, "adls-csv", ["SourceUrl=u"], WORKSPACE)
    assert "requirement:" not in standalone and "requirement" not in yaml.safe_load((tmp_path / "solo" / project_spec.PROJECT_FILE).read_text())


def test_deployments_from_catalog_projects_are_inventoried(data, tmp_path):
    from spotultra.commands.requirements import datasource as datasource_cmd
    from spotultra.commands.requirements import requirement as requirement_cmd

    root = Path(catalog_cmd.init()["catalog"])
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["data_source"]
    rid = requirement_cmd.run("new", None, None, None, "CRM", [crm])["requirement"]
    requirement_cmd.run("add", rid, None, "Pipeline by stage.")
    init_cmd.run(None, True, "adls-csv", ["SourceUrl=u"], WORKSPACE, requirement_ref=rid)
    folder = next((root / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR).iterdir())
    project = opening.open_project(folder)

    state.record(
        project,
        "semantic_model",
        name="CRM",
        workspace_id=WORKSPACE,
        item_id=MODEL_ITEM,
        definition_sha256="abc",
        deployed_at="2026-01-01T00:00:00Z",
        refresh_id=None,
    )
    deployed = catalog_inventory.inventory(root)["deployed"]
    assert len(deployed) == 1 and deployed[0]["recorded_utc"].endswith("Z")
    assert {k: v for k, v in deployed[0].items() if k != "recorded_utc"} == {
        "project": folder.name,
        "kind": "semantic_model",
        "name": "CRM",
        "requirement": rid,
        "workspace_id": WORKSPACE,
        "item_id": MODEL_ITEM,
        "deployed_at": "2026-01-01T00:00:00Z",
    }
    state.record(project, "semantic_model", refreshed_at="2026-01-01T00:01:00Z", refresh_id=7, connection_ids=["c1"])
    deployed = catalog_inventory.inventory(root)["deployed"]
    assert len(deployed) == 1 and deployed[0]["refreshed_at"] == "2026-01-01T00:01:00Z"
    assert "refresh_id" not in deployed[0] and "connection_ids" not in deployed[0]
    state.record(
        project, "discovery", name="CRM Discovery", workspace_id=WORKSPACE, item_id=DISCOVERY_ITEM, definition_sha256="def", deployed_at="2026-01-01T00:02:00Z"
    )
    deployed = catalog_inventory.inventory(root)["deployed"]
    assert [(e["kind"], e["item_id"]) for e in deployed] == [("semantic_model", MODEL_ITEM), ("discovery", DISCOVERY_ITEM)]
    assert catalog_cmd.status()["deployed"] == 2
    assert catalog_presentation.report(as_json=True)["state"]["deployed"] == deployed

    init_cmd.run(str(tmp_path / "chosen"), False, None, [], WORKSPACE, name="Pipeline Review", model=MODEL_ITEM, requirement_ref=rid)
    report_project = opening.open_project(tmp_path / "chosen" / "interactive-reports" / "Pipeline Review")
    state.record(report_project, "report", name="Pipeline Review", workspace_id=WORKSPACE, item_id=REPORT_ITEM, deployed_at="2026-01-01T00:05:00Z")
    state.record(report_project, "report", model_id=MODEL_ITEM)
    entry = catalog_inventory.inventory(root)["deployed"][-1]
    assert (entry["project"], entry["kind"], entry["requirement"], entry["item_id"], entry["model_id"]) == (
        report_project.guid,
        "report",
        rid,
        REPORT_ITEM,
        MODEL_ITEM,
    )
    assert report_project.home == root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR / report_project.guid

    assert state.forget(project, WORKSPACE, MODEL_ITEM) == 2
    assert [e["item_id"] for e in catalog_inventory.inventory(root)["deployed"]] == [DISCOVERY_ITEM, REPORT_ITEM]
    assert "item_id" not in state.item(project, "semantic_model") and state.item(project, "discovery")["item_id"] == DISCOVERY_ITEM
    assert state.forget(project, WORKSPACE, "nope") == 0
    (root / catalog_layout.INVENTORY_FILE).write_text("not json")
    with pytest.raises(ProjectError, match=r"inventory\.json: unreadable"):
        state.record(project, "semantic_model", workspace_id=WORKSPACE, item_id=LATER_MODEL_ITEM, deployed_at="2026-01-01T00:06:00Z")
    assert (root / catalog_layout.INVENTORY_FILE).read_text() == "not json"
    (root / catalog_layout.INVENTORY_FILE).write_text('{"deployed": {}}')
    with pytest.raises(ProjectError, match="is a list of deployments; it is left as it is"):
        catalog_inventory.inventory(root)
    (root / catalog_layout.INVENTORY_FILE).unlink()
    state.record(project, "semantic_model", workspace_id=WORKSPACE, item_id=LATER_MODEL_ITEM, deployed_at="2026-01-01T00:06:00Z")
    assert [e["item_id"] for e in catalog_inventory.inventory(root)["deployed"]] == [LATER_MODEL_ITEM]


def test_a_catalog_model_project_refuses_report_yaml(catalog_root):
    guid = "00000000-0000-4000-8000-000000000031"
    folder = make_project(catalog_root, catalog_layout.SEMANTIC_MODELS_DIR, guid, f"name: Shop\nworkspace: {WORKSPACE}\n{SOURCE}requirement: r-1\n")
    (folder / "model.yaml").write_text("name: Shop\n")
    assert opening.open_project(folder).requirement == "r-1"
    (folder / "report.yaml").write_text("name: Shop\npages: []\n")
    with pytest.raises(
        ProjectError,
        match=rf"report\.yaml does not belong in a semantic model project.*init --requirement r-1 --model .*--workspace {WORKSPACE}.*guide report-project",
    ):
        opening.open_project(folder)
    (folder / "spotultra.yaml").write_text(f"project: {guid}\nname: Shop\nworkspace: {WORKSPACE}\n{SOURCE}")
    with pytest.raises(ProjectError, match=r"report\.yaml does not belong in a semantic model project.*init --requirement <id> --model"):
        opening.open_project(folder)
    (folder / "report.yaml").unlink()
    assert opening.open_project(folder).requirement is None


def test_naming_convention_is_data_the_catalog_holds_and_the_user_edits(data, tmp_path, monkeypatch):
    from spotultra.commands.develop import check

    monkeypatch.chdir(tmp_path)
    root = Path(catalog_cmd.init()["catalog"])
    assert (
        catalog_naming.naming(root)
        == catalog_naming.naming_default()
        == {
            "semantic_model": "{name} Semantic Model",
            "report": "{name} Report",
            "discovery": "{name} Discovery",
            "probe": "{name} Probe",
            "profiling_lakehouse": "lh_{name}",
            "profiling_notebook": "nb_{name}",
            "profiling_pipeline": "pl_{name}",
        }
    )
    folder = make_project(root, catalog_layout.SEMANTIC_MODELS_DIR, "33333333-3333-4333-8333-333333333333", f"name: Sales\nworkspace: {WORKSPACE}\n{SOURCE}")
    assert naming.governed(folder) == root and naming.item("semantic_model", folder, "Sales") == "Sales Semantic Model"
    assert naming.item("report", folder, "Sales") == "Sales Report" and naming.item("discovery", folder, "Sales") == "Sales Discovery"
    solo = tmp_path / "solo"
    solo.mkdir()
    (solo / "spotultra.yaml").write_text(f"project: 33333333-3333-4333-8333-333333333334\nname: Sales\nworkspace: {WORKSPACE}\n{SOURCE}")
    with pytest.raises(ProjectError, match=r"names project 33333333-3333-4333-8333-333333333334, and the catalog has no folder for it"):
        opening.open_project(solo)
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
        check.run(opening.open_project(folder), None)
    (folder / "model.yaml").write_text("tables:\n  T:\n    m: '#table(type table [Id = number], {})'\n    columns: {Id: int64}\n")
    assert check.run(opening.open_project(folder), None)["model"] == "Sales Semantic Model"
    (folder / "model.yaml").write_text("name: Sales Semantic Model\ntables:\n  T:\n    m: '#table(type table [Id = number], {})'\n    columns: {Id: int64}\n")
    assert check.run(opening.open_project(folder), None)["model"] == "Sales Semantic Model"

    edited = (
        'semantic_model: "SM - {name}"\nreport: "RPT - {name} ({requirement})"\ndiscovery: "{name} Discovery"\nprobe: "{name} Probe"\n'
        'profiling_lakehouse: "lh_{name}"\nprofiling_notebook: "nb_{name}"\nprofiling_pipeline: "pl_{name}"\n'
    )
    catalog_naming.naming_path(root).write_text(edited)
    assert catalog_naming.naming(root)["semantic_model"] == "SM - {name}"
    assert naming.item("semantic_model", folder, "Sales") == "SM - Sales" and naming.item("report", linked, "Sales", "r-1") == "RPT - Sales (r-1)"
    with pytest.raises(Exception, match="expected 'SM - Sales'"):
        check.run(opening.open_project(folder), None)
    reported = catalog_presentation.report(as_json=True)["state"]["naming"]
    assert reported == {
        "file": str(catalog_naming.naming_path(root)),
        "semantic_model": "SM - {name}",
        "report": "RPT - {name} ({requirement})",
        "discovery": "{name} Discovery",
        "probe": "{name} Probe",
        "profiling_lakehouse": "lh_{name}",
        "profiling_notebook": "nb_{name}",
        "profiling_pipeline": "pl_{name}",
    }
    for bad, message in (
        ("- a list\n", "expected a mapping"),
        ("colour: x\n", "unknown kind 'colour'"),
        ("report: Fixed\n", "must be a text pattern containing {name}"),
        (
            'semantic_model: "{name} Model"\n',
            "every kind needs a pattern; missing:\nreport\ndiscovery\nprobe\nprofiling_lakehouse\nprofiling_notebook\nprofiling_pipeline",
        ),
    ):
        catalog_naming.naming_path(root).write_text(bad)
        with pytest.raises(ProjectError, match=message):
            catalog_naming.naming(root)
    catalog_naming.naming_path(root).write_text(edited.replace("SM - {name}", "{name} {nope}"))
    with pytest.raises(ProjectError, match="unknown placeholder"):
        naming.item("semantic_model", folder, "Sales")
    catalog_naming.naming_path(root).unlink()
    with pytest.raises(ProjectError, match=r"naming-conventions\.yaml is missing: the catalog has no naming convention"):
        catalog_naming.naming(root)
    assert "_settings/" in (root / catalog_layout.README_FILE).read_text() and "naming-conventions.yaml" in about_cmd.run()
    catalog_install.write_settings(root)
    assert catalog_naming.naming(root) == catalog_naming.naming_default()


def test_report_project_in_a_catalog_takes_and_keeps_the_convention_name(data, tmp_path, monkeypatch):
    from spotultra.commands.develop import check
    from spotultra.commands.shared.publish import building
    from spotultra.core import pbip
    from spotultra.core.model.semantic import Model

    monkeypatch.chdir(tmp_path)
    root = Path(catalog_cmd.init()["catalog"])
    tenant = Tenant(data)
    folder = make_project(
        root, catalog_layout.INTERACTIVE_REPORTS_DIR, "44444444-4444-4444-8444-444444444444", f"name: Sales\nworkspace: {WORKSPACE}\nmodel: {BOUND_MODEL}\n"
    )
    (folder / "report.yaml").write_text("name: Sales\npages:\n  - name: Overview\n    visuals:\n      - text: Hello\n        body: Hi\n")
    shape = Model("Sales Semantic Model", [], {})
    with pytest.raises(Exception, match=r"report\.yaml: name 'Sales' does not follow the catalog's naming convention .*expected 'Sales Report'"):
        replay(tenant, folder, lambda project, work: check.run(project, work, shape), command="check")
    (folder / "report.yaml").write_text("pages:\n  - name: Overview\n    visuals:\n      - text: Hello\n        body: Hi\n")
    assert replay(tenant, folder, lambda project, work: check.run(project, work, shape), command="check")["model"] == "Sales Semantic Model"
    built = replay(tenant, folder, lambda project, work: building.build_report(project, work, model=shape), command="report")
    assert pbip.identify(Path(built["folder"])) == ("Report", "Sales Report")


def test_check_names_the_template_file_and_the_slot_that_resolves_to_nothing(data, tmp_path, monkeypatch):
    from spotultra.commands.develop import check
    from spotultra.core.model.semantic import Model

    monkeypatch.chdir(tmp_path)
    root = Path(catalog_cmd.init()["catalog"])
    tenant = Tenant(data)
    folder = make_project(
        root, catalog_layout.INTERACTIVE_REPORTS_DIR, "44444444-4444-4444-8444-444444444444", f"name: Sales\nworkspace: {WORKSPACE}\nmodel: {BOUND_MODEL}\n"
    )
    (folder / "report.yaml").write_text("pages:\n  - name: Overview\n    visuals:\n      - text: Hello\n        body: Hi\n")
    shape = Model("Sales Semantic Model", [], {})

    def checked():
        return replay(tenant, folder, lambda project, work: check.run(project, work, shape), command="check")

    assert checked()["report"]["pages"] == 1
    template_file = catalog_records.report_template_dir(root) / "power-bi-theme.yaml"
    structure = yaml.safe_load(template_file.read_text())
    structure["visualStyles"]["*"]["*"]["title"][0]["fontColor"]["solid"]["color"] = "{{colors.brand}}"
    template_file.write_text(yaml.safe_dump(structure, sort_keys=False))
    with pytest.raises(
        Exception, match=r"power-bi-theme\.yaml: visualStyles\.\*\.\*\.title\[0\]\.fontColor\.solid\.color: slot \{\{colors\.brand\}\} names no theme value"
    ):
        checked()
    template_file.write_text(
        yaml.safe_dump(
            yaml.safe_load(
                (catalog_packaged.settings_source() / catalog_layout.REPORT_TEMPLATES_DIR / catalog_layout.DEFAULT_TEMPLATE / "power-bi-theme.yaml").read_text()
            ),
            sort_keys=False,
        )
    )
    styles_file = catalog_records.report_template_dir(root) / "styles.yaml"
    styles = yaml.safe_load(styles_file.read_text())
    styles["card"]["container"]["padding"][0]["properties"]["top"] = "{{layout.nope}}"
    styles_file.write_text(yaml.safe_dump(styles, sort_keys=False))
    with pytest.raises(Exception, match=r"styles\.yaml: card\.container\.padding\[0\]\.properties\.top: slot \{\{layout\.nope\}\} names no theme value"):
        checked()
    layout_file = catalog_records.report_template_dir(root) / "layout.yaml"
    layout_data = yaml.safe_load(layout_file.read_text())
    del layout_data["buttons"]["height"]
    layout_file.write_text(yaml.safe_dump(layout_data))
    with pytest.raises(Exception, match=r"layout\.yaml: `buttons\.height` is missing"):
        checked()
    with pytest.raises(Exception, match=r"layout\.yaml: `buttons\.height` is missing"):
        guide_cmd.run(str(folder), "report")
    template_file.unlink()
    with pytest.raises(ProjectError, match=r"power-bi-theme\.yaml is missing: the report template is incomplete"):
        checked()


def test_report_settings_are_read_from_the_catalog_not_the_package(data, monkeypatch):
    from spotultra.core import settings

    root = Path(catalog_cmd.init()["catalog"])
    folder = make_project(root, catalog_layout.SEMANTIC_MODELS_DIR, "55555555-5555-4555-8555-555555555555", f"name: Sales\nworkspace: {WORKSPACE}\n{SOURCE}")
    shipped = catalog_packaged.shipped_report_template()
    assert settings.report_template(folder) == shipped
    template = catalog_records.report_template_dir(root)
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
    guide = guide_cmd.run(str(folder), "report")
    assert "`sunburst`" in guide and "`sunburst`" in guide_cmd.run(section="report")
    assert "Page slots: 4 figures, 4 visuals, 3 slicers." in guide
    assert settings.visuals() == read["visuals"]
    del rules["limits"]
    (template / "rules.yaml").write_text(yaml.safe_dump(rules))
    with pytest.raises(Exception, match=r"rules\.yaml: `limits` section is missing"):
        guide_cmd.run(str(folder), "report")
    (template / "rules.yaml").unlink()
    with pytest.raises(ProjectError, match=r"rules\.yaml is missing: the report template is incomplete"):
        settings.report_template(folder)
    index = template.parent / catalog_layout.REPORT_TEMPLATES_FILE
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
    assert opening.open_project(folder).name == "Sales"


def test_init_writes_the_logos_and_names_the_default_without_touching_templates(data):
    root = Path(catalog_install.create()["catalog"])
    home = catalog_logos.logos_dir(root)
    shipped = catalog_packaged.settings_source() / catalog_layout.REPORT_TEMPLATES_DIR / catalog_layout.LOGOS_DIR
    assert home == root / catalog_layout.SETTINGS_DIR / catalog_layout.REPORT_TEMPLATES_DIR / "_logos"
    assert sorted(p.name for p in home.iterdir()) == ["default-logo.json", "spotultra-logo.png"]
    assert json.loads((home / catalog_layout.DEFAULT_LOGO_FILE).read_text()) == {"default": "spotultra-logo"}
    assert catalog_logos.default_logo(root) == home / "spotultra-logo.png"
    assert catalog_logos.default_logo(root).read_bytes() == (shipped / "spotultra-logo.png").read_bytes()
    with Image.open(catalog_logos.default_logo(root)) as image:
        assert image.format == "PNG" and min(image.size) > 0
    assert catalog_logos.logos(root) == [{"logo": "spotultra-logo", "file": "spotultra-logo.png", "default": True}]
    assert [t["name"] for t in catalog_records.report_templates(root)] == [catalog_layout.DEFAULT_TEMPLATE]
    assert catalog_content.read_assets(catalog_records.report_template_dir(root)) == {}
    catalog_logos.default_logo(root).unlink()
    with pytest.raises(ProjectError, match="default logo 'spotultra-logo' is not in"):
        catalog_logos.default_logo(root)


def test_logo_adds_lists_and_changes_the_default_and_leaves_templates_alone(data, tmp_path, monkeypatch):
    from spotultra.commands.design.templates import report_template

    root = Path(catalog_install.create()["catalog"])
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
        report_template.run("logo", None, file=str(tmp_path / "dot" / "settings.yaml"))
    with pytest.raises(ProjectError, match="no logo is called 'missing'"):
        report_template.run("logo", "missing", default=True)
    with pytest.raises(ProjectError, match="--default names the logo"):
        report_template.run("logo", None, default=True)
    with pytest.raises(ProjectError, match="takes `--file <image>`"):
        report_template.run("logo", "contoso")
    with pytest.raises(ProjectError, match="--logo gives one of the catalog's logos to a template made from an example"):
        report_template.run("new", None, name="Other", logo_name="contoso")
    assert report_template.run("logo", "contoso", default=True) == {"default": "contoso"}
    assert json.loads((catalog_logos.logos_dir(root) / catalog_layout.DEFAULT_LOGO_FILE).read_text()) == {"default": "contoso"}
    assert catalog_logos.default_logo(root).name == "contoso.png" and catalog_logos.logo(root, "house-mark").name == "house-mark.png"
    for t in catalog_records.report_templates(root):
        assert catalog_content.read_assets(root / catalog_layout.SETTINGS_DIR / catalog_layout.REPORT_TEMPLATES_DIR / t["report_template"]) == {}


def test_evidence_of_a_project_in_a_chosen_directory_is_written_beside_its_files(catalog_root, tmp_path):
    files = tmp_path / "chosen" / "semantic-models" / "Shop"
    files.mkdir(parents=True)
    guid = str(uuid.uuid4())
    folder = make_project(catalog_root, catalog_layout.SEMANTIC_MODELS_DIR, guid, f"name: Shop\nworkspace: {WORKSPACE}\n", directory=files)
    home = catalog_root / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR / guid
    project = opening.open_project(folder)
    assert project.evidence == files.resolve() / "evidence" and project.work == home / ".spotultra"
    assert catalog_state.evidence(home) == files.resolve() / "evidence"
