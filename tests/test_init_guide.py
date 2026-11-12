import argparse

import pytest

from spotultra.cli import parser as cli_parser
from spotultra.cli import reference as cli_reference
from spotultra.commands.develop import guide as guide_cmd
from spotultra.commands.develop import init as init_cmd
from spotultra.commands.develop import workflow as workflow_cmd
from spotultra.commands.sources import sources as sources_cmd
from spotultra.core import library, project
from spotultra.errors import AuthError, ProjectError, ServiceError

BASELINE_GUIDE_CHARS = 8198
GROWTH_BUDGET_CHARS = 7000


class Workspace:
    def __init__(self, items=None, error=None):
        self.items, self.error = items or {}, error

    def workspace_id(self, workspace):
        if self.error:
            raise self.error
        return "ws"

    def find(self, workspace, item_type, name):
        return self.items.get((item_type, name))


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    fake = Workspace(error=ServiceError("offline"))
    monkeypatch.setattr(init_cmd, "fabric", fake)
    return fake


@pytest.mark.parametrize("template", sorted(library.sources()))
def test_init_writes_a_resolvable_project_for_every_template(workbench, template):
    declared = library.sources()[template].get("parameters") or {}
    params = [f"{k}=x" for k, v in declared.items() if not (isinstance(v, dict) and "default" in v)]
    text = init_cmd.run(str(workbench / "p"), template, params, "WS", None, "Sales")
    loaded = project.load(workbench / "p")
    assert (loaded.name, loaded.workspace, loaded.source["template"]) == ("Sales", "WS", template)
    assert project.resolve_source(loaded)["expressions"]["Source"]
    table_m = project.resolve_source(loaded)["table_m"].strip()
    path = str(workbench / "p" / "spotultra.yaml")
    assert text.startswith(f"wrote {path}\n") and table_m in text
    assert len(text) <= len("wrote " + path) + len(table_m) + 200, len(text)
    assert "# SpotUltra authoring guide" not in text and "## Command reference" not in text


def test_init_validates_params_and_existing_file(workbench):
    with pytest.raises(ProjectError, match="needs --param for Server, Database"):
        init_cmd.run(str(workbench), "sql", [], "WS")
    with pytest.raises(ProjectError, match=r"has no parameters \['Port'\]"):
        init_cmd.run(str(workbench), "sql", ["Server=a", "Database=b", "Port=1"], "WS")
    with pytest.raises(ProjectError, match="NAME=VALUE"):
        init_cmd.run(str(workbench), "sql", ["Server"], "WS")
    init_cmd.run(str(workbench), "adls-csv", ["SourceUrl=https://a.example/c"], "WS", "conn")
    assert project.load(workbench).connection == "conn" and project.load(workbench).source["params"] == {"SourceUrl": "https://a.example/c"}
    with pytest.raises(ProjectError, match="--force"):
        init_cmd.run(str(workbench), "adls-csv", ["SourceUrl=u"], "WS")
    init_cmd.run(str(workbench), "adls-csv", ["SourceUrl=u"], "WS", force=True)


def test_cli_init_parses_repeated_params(workbench):
    args = cli_parser.build().parse_args(
        ["init", "-p", str(workbench), "--template", "sql", "--param", "Server=s", "--param", "Database=d", "--workspace", "W"]
    )
    assert args.param == ["Server=s", "Database=d"] and args.workspace == "W"


def test_reference_lists_every_command_and_flag():
    text = cli_reference.text()
    sub = next(a for a in cli_parser.build()._actions if isinstance(a, argparse._SubParsersAction))
    for name, command in sub.choices.items():
        if name in cli_reference.CATALOG_COMMANDS:
            assert f"`spotultra {name}`" not in text and f"`spotultra {name} " not in text
            continue
        line = next(line for line in text.splitlines() if line.startswith(f"- `spotultra {name}"))
        for action in command._actions:
            if action.option_strings and action.dest not in ("help", "project", "json"):
                assert max(action.option_strings, key=len) in line, (name, action.dest)


def test_guide_prints_the_body_and_serves_leaves_by_step(project_dir, monkeypatch):
    monkeypatch.chdir(project_dir)
    (project_dir / "spotultra.yaml").write_text("name: Shop\nworkspace: W\nsource: {template: sql, params: {Server: s, Database: d}}\n")
    body = guide_cmd.run(reference=cli_reference.text())
    assert "## Workflow" in body and "## Rules that save iterations" in body and "## Command reference" in body
    assert "## model.yaml" not in body and "## report.yaml" not in body and "## The report template" not in body
    model = guide_cmd.run(str(project_dir), "model")
    assert "## model.yaml" in model and "This project's source template: sql" in model and "table_m:" in model
    assert "## checks.yaml" not in model and "## Workflow" not in model
    report = guide_cmd.run(section="report")
    assert "## report.yaml" in report and "Slicer modes: between, dropdown, list" in report
    assert "## The report template" in report and "- `matrix`: rows, columns, values; also `heatmap: true`, `databars: true` as a key of the visual" in report
    assert "a text box (`text: Title`" in report and "a list of `{name, visuals}`" in report
    assert "## model.yaml" not in report
    assert guide_cmd.run(str(project_dir)) == guide_cmd.run(str(project_dir), "model")
    hardening = guide_cmd.run(section="hardening")
    assert "## Production hardening" in hardening and "## checks.yaml" in hardening and "## model.yaml" not in hardening
    review = guide_cmd.run(section="review")
    assert "## Prototype review" in review and "spotultra workflow production" in review and "## checks.yaml" not in review
    with pytest.raises(ProjectError, match="unknown guide section"):
        guide_cmd.run(section="pages")


def test_production_project_gets_checks_with_the_model_section(project_dir):
    (project_dir / "spotultra.yaml").write_text("name: Shop\nworkspace: W\nsource: {template: sql, params: {Server: s, Database: d}}\nworkflow: production\n")
    model = guide_cmd.run(str(project_dir), "model")
    assert "## model.yaml" in model and "## checks.yaml" in model


def test_guide_follows_the_project_step_to_its_workflow_close(project_dir):
    from spotultra.commands.shared import state

    (project_dir / "spotultra.yaml").write_text("name: Shop\nworkspace: W\nsource: {template: sql, params: {Server: s, Database: d}}\n")
    loaded = project.load(project_dir)
    assert guide_cmd.step(loaded) == "model"
    state.record(loaded, "SemanticModel", "Shop", refreshed_at="2026-01-01T00:00:00Z")
    assert guide_cmd.step(loaded) == "report-project" and guide_cmd.run(str(project_dir)).startswith("## Interactive report project")
    text = workflow_cmd.run(str(project_dir), "production")
    assert text.startswith("workflow: production") and "## Production hardening" in text and "## checks.yaml" in text
    assert project.load(project_dir).workflow == "production" and (project_dir / "spotultra.yaml").read_text().count("workflow:") == 1
    assert guide_cmd.step(project.load(project_dir)) == "hardening" and guide_cmd.run(str(project_dir)).startswith("## Production hardening")
    back = workflow_cmd.run(str(project_dir), "prototype")
    assert back.startswith("workflow: prototype") and "## Interactive report project" in back and project.load(project_dir).workflow == "prototype"
    assert workflow_cmd.run(str(project_dir)).startswith("workflow: prototype")
    with pytest.raises(ProjectError, match="one of prototype, production"):
        project.set_workflow(project_dir, "staging")


def test_init_records_the_workflow_only_when_not_the_default(workbench):
    text = init_cmd.run(str(workbench / "a"), "adls-csv", ["SourceUrl=u"], "WS")
    assert "workflow: prototype" in text and "workflow" not in (workbench / "a" / "spotultra.yaml").read_text()
    text = init_cmd.run(str(workbench / "b"), "adls-csv", ["SourceUrl=u"], "WS", workflow="production")
    assert "workflow: production" in text and project.load(workbench / "b").workflow == "production"
    args = cli_parser.build().parse_args(["init", "-p", "x", "--template", "sql", "--workspace", "W", "--workflow", "production"])
    assert args.workflow == "production" and cli_parser.build().parse_args(["workflow", "production"]).name == "production"
    with pytest.raises(ProjectError, match="`workflow` is one of prototype, production"):
        (workbench / "b" / "spotultra.yaml").write_text("name: b\nworkspace: W\nworkflow: hardening\n")
        project.load(workbench / "b")


def test_guide_growth_is_capped(project_dir, monkeypatch):
    monkeypatch.chdir(project_dir)
    printed = guide_cmd.run(reference=cli_reference.text()) + guide_cmd.run(section="model") + guide_cmd.run(section="report")
    assert len(printed) <= BASELINE_GUIDE_CHARS + GROWTH_BUDGET_CHARS, len(printed)
    assert len(guide_cmd.run(reference=cli_reference.text())) <= 8700


def test_guide_model_example_builds_offline(workbench):
    import re

    from spotultra import config
    from spotultra.commands.develop import check

    block = re.search(r"## model.yaml\n\n```yaml\n(.*?)```", (config.data_root() / "GUIDE.md").read_text(), re.S).group(1)
    (workbench / "model.yaml").write_text(block.replace("measures:", "  Date:\n    m: 'x'\n    columns: {Date: date}\nmeasures:", 1))
    (workbench / "spotultra.yaml").write_text("name: Sales Analytics\nworkspace: W\nsource: {template: adls-delta, params: {SourceUrl: u}}\n")
    assert check.run(project.load(workbench))["warnings"] == []
    from spotultra.commands.shared import publish

    model, _ = publish.load_model(project.load(workbench))
    assert "Clean" in model.expressions and "Clean(Source" in next(t.m for t in model.tables if t.name == "Sales")


def test_init_lists_foreign_same_named_items_in_one_line(workbench, offline):
    offline.error = None
    offline.items = {("SemanticModel", "Sales"): "m1", ("Report", "Sales"): "r1", ("SemanticModel", "Sales Discovery"): "d1"}
    text = init_cmd.run(str(workbench), "adls-csv", ["SourceUrl=u"], "WS", None, "Sales")
    [line] = [line for line in text.splitlines() if "refuse to overwrite" in line]
    assert "SemanticModel 'Sales' (id m1)" in line and "Report 'Sales' (id r1)" in line and "SemanticModel 'Sales Discovery' (id d1)" in line
    assert "--replace" in line


def test_init_says_when_no_same_named_items_exist(workbench, offline):
    offline.error = None
    text = init_cmd.run(str(workbench), "adls-csv", ["SourceUrl=u"], "WS", None, "Sales")
    assert "same-named workspace items: none; `--replace` is not needed" in text


def test_init_lookup_failure_still_writes_the_file(workbench, offline):
    offline.error = AuthError("not signed in: run `spotultra auth login`")
    text = init_cmd.run(str(workbench), "adls-csv", ["SourceUrl=u"], "WS", None, "Sales")
    assert (workbench / "spotultra.yaml").exists()
    assert "could not check the workspace for same-named items: not signed in" in text


def test_every_yaml_block_in_the_guide_loads():
    import re

    import yaml

    from spotultra import config

    blocks = re.findall(r"```yaml\n(.*?)```", (config.data_root() / "GUIDE.md").read_text(), re.S)
    assert len(blocks) >= 4
    for block in blocks:
        assert yaml.safe_load(block) is not None


def test_guide_project_example_loads(workbench):
    import re

    from spotultra import config

    block = re.search(r"## spotultra.yaml\n\n```yaml\n(.*?)```", (config.data_root() / "GUIDE.md").read_text(), re.S).group(1)
    (workbench / "spotultra.yaml").write_text(block)
    loaded = project.load(workbench)
    assert loaded.source["sample_rows"] == 100000 and loaded.connection == "My ADLS connection"


def test_sources_listing_names_each_template_parameter():
    listed = {s["template"]: s for s in sources_cmd.listing()}
    assert listed["adls-delta"]["params"] == "SourceUrl" and listed["sql"]["params"] == "Server, Database"
    assert listed["adls-parquet"]["verified"] is True


def test_catalog_model_project_step_moves_to_the_report_project(project_dir, monkeypatch):
    from spotultra.commands.shared import state

    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(project_dir / "dot"))
    monkeypatch.delenv("SPOTULTRA_CATALOG", raising=False)
    (project_dir / "spotultra.yaml").write_text("name: Shop\nworkspace: W\nsource: {template: sql, params: {Server: s, Database: d}}\nrequirement: r-1\n")
    loaded = project.load(project_dir)
    assert guide_cmd.step(loaded) == "model"
    state.record(loaded, "SemanticModel", "Shop", refreshed_at="2026-01-01T00:00:00Z")
    assert guide_cmd.step(loaded) == "report-project"
    text = guide_cmd.run(str(project_dir))
    assert (
        text.startswith("## Interactive report project") and 'init --requirement <id> --model "<deployed model name>"' in text and "## report.yaml" not in text
    )
    assert "never holds report.yaml" in guide_cmd.run(section="report-project")
    assert cli_parser.build().parse_args(["guide", "report-project"]).section == "report-project"
    workflow_cmd.run(str(project_dir), "production")
    assert guide_cmd.step(project.load(project_dir)) == "hardening"


def test_guide_for_a_fresh_project_prints_the_workflow_until_discover_has_run(workbench):
    init_cmd.run(str(workbench), "adls-delta", ["SourceUrl=u"], "WS", None, "Sales")
    text = guide_cmd.run(str(workbench), reference=cli_reference.text())
    assert text.startswith("# SpotUltra authoring guide") and "## Workflow" in text and "`spotultra discover` writes `profile.md`" in text
    assert "## Command reference" in text and "## model.yaml" not in text
    assert text == guide_cmd.run(reference=cli_reference.text()) and workflow_cmd.run(str(workbench)).startswith("workflow: prototype")
    assert "## Workflow" in workflow_cmd.run(str(workbench))
    (workbench / "model.yaml").write_text("name: Sales\ntables: {}\n")
    assert guide_cmd.run(str(workbench), reference=cli_reference.text()).startswith("## model.yaml")
