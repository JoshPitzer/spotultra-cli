import argparse

import pytest
from catalog_test_support import MODEL_PROJECT, SOURCES_AS_M, WORKSPACE

from spotultra.cli import parser as cli_parser
from spotultra.cli import reference as cli_reference
from spotultra.commands.develop import guide as guide_cmd
from spotultra.commands.develop import workflow as workflow_cmd
from spotultra.commands.develop.init import command as init_cmd
from spotultra.commands.sources import sources as sources_cmd
from spotultra.core import library, project
from spotultra.errors import ProjectError

HEAD = f"project: {MODEL_PROJECT}\n"

BASELINE_GUIDE_CHARS = 8198
GROWTH_BUDGET_CHARS = 7624


@pytest.mark.parametrize("template", sorted(library.sources()))
def test_init_writes_a_resolvable_project_for_every_template(workbench, template):
    declared = library.sources()[template].get("parameters") or {}
    params = [f"{k}=x" for k, v in declared.items() if not (isinstance(v, dict) and "default" in v)]
    text = init_cmd.run(str(workbench / "p"), False, template, params, WORKSPACE, None, "Sales")
    loaded = project.load(workbench / "p")
    assert (loaded.name, loaded.workspace, loaded.source["template"]) == ("Sales", WORKSPACE, template)
    assert project.resolve_source(loaded, templates=library.sources())["expressions"]["Source"]
    table_m = project.resolve_source(loaded, templates=library.sources())["table_m"].strip()
    path = str(workbench / "p" / "spotultra.yaml")
    assert text.startswith(f"wrote {path}\n") and table_m in text
    assert len(text) <= len("wrote " + path) + len(table_m) + 200, len(text)
    assert "# SpotUltra authoring guide" not in text and "## Command reference" not in text


def test_init_validates_params_and_existing_file(workbench):
    with pytest.raises(ProjectError, match="needs --param for:\nServer: the connector's server\nDatabase: the connector's database"):
        init_cmd.run(str(workbench), False, "sql", [], WORKSPACE)
    with pytest.raises(ProjectError, match="has no parameters:\nPort\nits parameters:\nServer\nDatabase"):
        init_cmd.run(str(workbench), False, "sql", ["Server=a", "Database=b", "Port=1"], WORKSPACE)
    with pytest.raises(ProjectError, match="NAME=VALUE"):
        init_cmd.run(str(workbench), False, "sql", ["Server"], WORKSPACE)
    init_cmd.run(str(workbench), False, "adls-csv", ["SourceUrl=https://a.example/c"], WORKSPACE, WORKSPACE)
    assert project.load(workbench).connection == WORKSPACE and project.load(workbench).source["params"] == {"SourceUrl": "https://a.example/c"}
    with pytest.raises(ProjectError, match="--force"):
        init_cmd.run(str(workbench), False, "adls-csv", ["SourceUrl=u"], WORKSPACE)
    init_cmd.run(str(workbench), False, "adls-csv", ["SourceUrl=u"], WORKSPACE, force=True)


def test_cli_init_parses_repeated_params(workbench):
    args = cli_parser.build().parse_args(
        ["init", "--directory", str(workbench), "--template", "sql", "--param", "Server=s", "--param", "Database=d", "--workspace", WORKSPACE]
    )
    assert args.param == ["Server=s", "Database=d"] and args.workspace == WORKSPACE and args.directory == str(workbench)


def test_reference_lists_every_command_and_flag():
    text = cli_reference.text()
    sub = next(a for a in cli_parser.build()._actions if isinstance(a, argparse._SubParsersAction))
    for name, command in sub.choices.items():
        if name in cli_reference.CATALOG_COMMANDS:
            assert f"`spotultra {name}`" not in text and f"`spotultra {name} " not in text
            continue
        line = next(line for line in text.splitlines() if line.startswith(f"- `spotultra {name}"))
        for action in command._actions:
            if action.option_strings and action.dest not in ("help", "project", "json", "authorized_by_user", "approved_by_user"):
                assert max(action.option_strings, key=len) in line, (name, action.dest)


def test_guide_prints_the_body_and_serves_leaves_by_step(project_dir, monkeypatch):
    monkeypatch.chdir(project_dir)
    (project_dir / "spotultra.yaml").write_text(HEAD + f"name: Shop\nworkspace: {WORKSPACE}\nsource: {{template: sql, params: {{Server: s, Database: d}}}}\n")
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
    (project_dir / "spotultra.yaml").write_text(
        HEAD + f"name: Shop\nworkspace: {WORKSPACE}\nsource: {{template: sql, params: {{Server: s, Database: d}}}}\nworkflow: production\n"
    )
    model = guide_cmd.run(str(project_dir), "model")
    assert "## model.yaml" in model and "## checks.yaml" in model


def test_guide_follows_the_project_step_to_its_workflow_close(project_dir):
    from spotultra.commands.shared import state
    from spotultra.commands.shared.session import opening

    (project_dir / "spotultra.yaml").write_text(HEAD + f"name: Shop\nworkspace: {WORKSPACE}\nsource: {{template: sql, params: {{Server: s, Database: d}}}}\n")
    loaded = opening.open_project(project_dir)
    assert guide_cmd.step(loaded) == "model"
    state.record(loaded, "semantic_model", name="Shop", refreshed_at="2026-01-01T00:00:00Z")
    assert guide_cmd.step(loaded) == "report-project" and guide_cmd.run(str(project_dir)).startswith("## Interactive report project")
    text = workflow_cmd.run(str(project_dir), "production")
    assert text.startswith("workflow: production") and "## Production hardening" in text and "## checks.yaml" in text
    assert project.load(project_dir).workflow == "production" and (project_dir / "spotultra.yaml").read_text().count("workflow:") == 1
    assert guide_cmd.step(opening.open_project(project_dir)) == "hardening" and guide_cmd.run(str(project_dir)).startswith("## Production hardening")
    back = workflow_cmd.run(str(project_dir), "prototype")
    assert back.startswith("workflow: prototype") and "## Interactive report project" in back and project.load(project_dir).workflow == "prototype"
    assert workflow_cmd.run(str(project_dir)).startswith("workflow: prototype")
    with pytest.raises(ProjectError, match="one of:\nprototype\nproduction"):
        project.set_workflow(loaded, "staging")


def test_init_records_the_workflow_only_when_not_the_default(workbench):
    text = init_cmd.run(str(workbench / "a"), False, "adls-csv", ["SourceUrl=u"], WORKSPACE)
    assert "workflow: prototype" in text and "workflow" not in (workbench / "a" / "spotultra.yaml").read_text()
    text = init_cmd.run(str(workbench / "b"), False, "adls-csv", ["SourceUrl=u"], WORKSPACE, workflow="production")
    assert "workflow: production" in text and project.load(workbench / "b").workflow == "production"
    args = cli_parser.build().parse_args(["init", "--in-catalog", "--template", "sql", "--workspace", WORKSPACE, "--workflow", "production"])
    assert args.workflow == "production" and cli_parser.build().parse_args(["workflow", "production"]).name == "production"
    with pytest.raises(ProjectError, match=r"`workflow` \(default prototype\) is one of:\nprototype\nproduction"):
        (workbench / "b" / "spotultra.yaml").write_text(f"name: b\nworkspace: {WORKSPACE}\nworkflow: hardening\n")
        project.load(workbench / "b")


def test_guide_growth_is_capped(project_dir, monkeypatch):
    monkeypatch.chdir(project_dir)
    printed = guide_cmd.run(reference=cli_reference.text()) + guide_cmd.run(section="model") + guide_cmd.run(section="report")
    assert len(printed) <= BASELINE_GUIDE_CHARS + GROWTH_BUDGET_CHARS, len(printed)
    assert len(guide_cmd.run(reference=cli_reference.text())) <= 8700


def test_the_model_guide_says_which_column_keys_are_for_source_tables_only(project_dir, monkeypatch):
    monkeypatch.chdir(project_dir)
    text = guide_cmd.run(section="model")
    assert "labels, else, else_sort (" in text and "`source:` tables only: from, m, culture, strict, source_type." in text


def test_guide_model_example_builds_offline(workbench):
    import re

    from spotultra import config
    from spotultra.commands.develop import check

    block = re.search(r"## model.yaml\n\n```yaml\n(.*?)```", (config.data_root() / "GUIDE.md").read_text(), re.S).group(1)
    (workbench / "model.yaml").write_text(block.replace("measures:", "  Date:\n    m: 'x'\n    columns: {Date: date}\nmeasures:", 1))
    (workbench / "spotultra.yaml").write_text(f"name: Sales Analytics\nworkspace: {WORKSPACE}\nsource: {{template: adls-delta, params: {{SourceUrl: u}}}}\n")
    assert check.run(project.load(workbench), None)["warnings"] == [
        config.data("messages", "core", "model.yaml")["column"]["no_fold"].format(table="Customer", column="Joined")
    ]
    from spotultra.commands.shared.publish import loading

    model, _ = loading.load_model(project.load(workbench))
    assert "Clean" in model.expressions and "Clean(Source" in next(t.m for t in model.tables if t.name == "Sales")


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
    assert loaded.source["sample_rows"] == 1000 and loaded.connection == "<connection GUID>"


def test_sources_listing_names_each_template_parameter():
    listed = {s["template"]: s for s in sources_cmd.listing()}
    assert listed["adls-delta"]["params"] == "SourceUrl" and listed["sql"]["params"] == "Server, Database"
    assert listed["adls-parquet"]["verified"] is True


def test_catalog_model_project_step_moves_to_the_report_project(project_dir, monkeypatch):
    from spotultra.commands.shared import state
    from spotultra.commands.shared.session import opening

    (project_dir / "spotultra.yaml").write_text(
        HEAD + f"name: Shop\nworkspace: {WORKSPACE}\nsource: {{template: sql, params: {{Server: s, Database: d}}}}\nrequirement: r-1\n"
    )
    loaded = opening.open_project(project_dir)
    assert guide_cmd.step(loaded) == "model"
    state.record(loaded, "semantic_model", name="Shop", refreshed_at="2026-01-01T00:00:00Z")
    assert guide_cmd.step(loaded) == "report-project"
    text = guide_cmd.run(str(project_dir))
    assert text.startswith("## Interactive report project") and "init --requirement <id> --model <dataset GUID>" in text and "## report.yaml" not in text
    assert "never holds report.yaml" in guide_cmd.run(section="report-project")
    assert cli_parser.build().parse_args(["guide", "report-project"]).section == "report-project"
    workflow_cmd.run(str(project_dir), "production")
    assert guide_cmd.step(opening.open_project(project_dir)) == "hardening"


def test_guide_for_a_fresh_project_prints_the_workflow_until_discover_has_run(workbench):
    init_cmd.run(str(workbench), False, "adls-delta", ["SourceUrl=u"], WORKSPACE, None, "Sales")
    text = guide_cmd.run(str(workbench), reference=cli_reference.text())
    assert text.startswith("# SpotUltra authoring guide") and "## Workflow" in text and "`spotultra discover` writes `profile.md`" in text
    assert "## Command reference" in text and "## model.yaml" not in text
    assert text == guide_cmd.run(reference=cli_reference.text()) and workflow_cmd.run(str(workbench)).startswith("workflow: prototype")
    assert "## Workflow" in workflow_cmd.run(str(workbench))
    (workbench / "model.yaml").write_text("name: Sales\ntables: {}\n")
    assert guide_cmd.run(str(workbench), reference=cli_reference.text()).startswith("## model.yaml")


@pytest.mark.parametrize("given", SOURCES_AS_M, ids=[s["type"] for s in SOURCES_AS_M])
def test_init_writes_a_source_file_into_spotultra_yaml_laid_over_the_custom_template(workbench, tmp_path, given):
    import yaml

    file = tmp_path / "source.yaml"
    file.write_text(given["text"])
    key, value = given["override"]
    text = init_cmd.run(str(workbench / "p"), False, None, [f"{key}={value}"], WORKSPACE, None, "Sales", source_file=str(file))
    loaded = project.load(workbench / "p")
    declared = yaml.safe_load(given["text"]).get("parameters") or {}
    assert loaded.source == {"parameters": declared, **yaml.safe_load(given["text"]), "params": {**given["params"], key: value}, "template": "custom"}
    resolved = project.resolve_source(loaded, templates=library.sources())
    assert resolved["expressions"]["Source"] == given["source_m"] and resolved["table_m"].strip() in text
    assert set(resolved["expressions"]) == {*declared, "Source"}
    model = guide_cmd.run(str(workbench / "p"), "model")
    assert "This project's source: its own M" in model and given["source_m"] in model and "Web.Contents" not in model
    args = cli_parser.build().parse_args(["init", "--in-catalog", "--source-file", str(file), "--workspace", WORKSPACE])
    assert args.source_file == [str(file)] and args.template == []
    file.write_text(given["text"].replace("params:", "unused:", 1))
    if declared:
        with pytest.raises(ProjectError, match="source needs params"):
            init_cmd.run(str(workbench / "q"), False, None, [], WORKSPACE, source_file=str(file))
        assert not (workbench / "q").exists()
    else:
        init_cmd.run(str(workbench / "q"), False, None, [], WORKSPACE, source_file=str(file))
        assert set(project.resolve_source(project.load(workbench / "q"), templates=library.sources())["expressions"]) == {"Source"}


def test_init_takes_exactly_one_of_template_source_file_and_model(workbench, tmp_path):
    file = tmp_path / "source.yaml"
    file.write_text(SOURCES_AS_M[0]["text"])
    for template, source_file, model in (("sql", str(file), None), (None, None, None), (None, str(file), WORKSPACE), ("sql", None, WORKSPACE)):
        with pytest.raises(ProjectError, match="init needs one of:\n--template <source template> for a model project"):
            init_cmd.run(str(workbench / "p"), False, template, [], WORKSPACE, model=model, source_file=source_file)
    assert not (workbench / "p").exists()


@pytest.mark.parametrize("registered", [False, True])
def test_workflow_refuses_before_writing_outside_recorded_project(project_dir, tmp_path, registered):
    folder = tmp_path / "other"
    folder.mkdir()
    guid = MODEL_PROJECT if registered else "00000000-0000-4000-8000-000000000091"
    config_file = folder / "spotultra.yaml"
    config_file.write_text(f"project: {guid}\nworkspace: {WORKSPACE}\n")
    original = config_file.read_bytes()
    with pytest.raises(ProjectError):
        workflow_cmd.run(str(folder), "production")
    assert config_file.read_bytes() == original


def test_model_with_report_file_is_rejected_consistently_before_workflow_write(project_dir):
    from spotultra.commands.shared.session import opening

    (project_dir / "report.yaml").write_text("name: Example\n")
    original = (project_dir / "spotultra.yaml").read_bytes()
    for operation in (project.load, opening.open_project, lambda path: workflow_cmd.run(str(path), "production")):
        with pytest.raises(ProjectError, match="does not belong in a semantic model project"):
            operation(project_dir)
    assert (project_dir / "spotultra.yaml").read_bytes() == original


@pytest.mark.parametrize("override", [None, "", "00000000-0000-4000-8000-000000000092"])
def test_workspace_override_is_applied_at_opening(project_dir, monkeypatch, override):
    from spotultra.commands.shared.session import opening

    if override is None:
        monkeypatch.delenv("SPOTULTRA_WORKSPACE", raising=False)
    else:
        monkeypatch.setenv("SPOTULTRA_WORKSPACE", override)
    assert opening.open_project(project_dir).workspace == (override or WORKSPACE)
    assert project.load(project_dir).workspace == WORKSPACE
    assert project.load(project_dir, workspace_override="explicit").workspace == "explicit"


@pytest.mark.parametrize("existing", [False, True])
def test_init_checks_project_file_kind_before_writing(workbench, project_dir, tmp_path, existing, capsys):
    from spotultra.cli import app

    folder = project_dir if existing else tmp_path / "separate"
    folder.mkdir(exist_ok=True)
    (folder / "report.yaml").write_text("name: Separate report\n")
    records = {path: path.read_bytes() for path in workbench.rglob("project.json")}
    before = {path: path.read_bytes() for path in folder.iterdir() if path.is_file()}
    argv = ["init", "--directory", str(folder), "--template", "adls-delta", "--param", "SourceUrl=u", "--workspace", WORKSPACE]
    with pytest.raises(SystemExit) as stopped:
        app.main([*argv, "--force"] if existing else argv)
    assert stopped.value.code == 2 and "does not belong in a semantic model project" in capsys.readouterr().err
    assert {path: path.read_bytes() for path in folder.iterdir() if path.is_file()} == before
    assert {path: path.read_bytes() for path in workbench.rglob("project.json")} == records


def test_misplaced_report_without_workspace_gives_an_actionable_command(project_dir, monkeypatch, capsys):
    from spotultra.cli import app

    monkeypatch.delenv("SPOTULTRA_WORKSPACE", raising=False)
    config_file = project_dir / "spotultra.yaml"
    config_file.write_text(HEAD + "name: Shop\n")
    before = config_file.read_bytes()
    (project_dir / "report.yaml").write_text("name: Separate report\n")
    with pytest.raises(SystemExit) as stopped:
        app.main(["workflow", "production", "-p", str(project_dir)])
    assert stopped.value.code == 2 and "--workspace <workspace GUID>" in capsys.readouterr().err
    assert config_file.read_bytes() == before
