import json

import pytest
from catalog_test_support import MODEL_PROJECT, REPORT_PROJECT, WORKSPACE, make_project

from spotultra.cli import parser as cli_parser
from spotultra.commands.operate import remove_project
from spotultra.commands.shared import state
from spotultra.commands.shared.session import opening, project_records
from spotultra.core import project, requirement
from spotultra.core.catalog import layout as catalog_layout
from spotultra.errors import ProjectError
from spotultra.exchange import layout

OTHER = "00000000-0000-4000-8000-000000000009"


def _downloads(kind: str, guid: str, home):
    return layout.project_subject(kind, guid, home / project.WORK_DIR).downloads


def _registered(catalog_root, kind: str, guid: str):
    home = requirement.locate(catalog_root, requirement.create(catalog_root, "Sales")[layout.names()["requirement_record"]["requirement"]])
    requirement.register_project(home, kind, guid)
    return home


def test_the_cli_takes_the_project_guid_and_force():
    args = cli_parser.build().parse_args(["remove-project", MODEL_PROJECT, "--force"])
    assert (args.guid, args.force) == (MODEL_PROJECT, True)
    assert cli_parser.build().parse_args(["remove-project", MODEL_PROJECT]).force is False


def test_a_model_project_in_the_catalog_is_removed_with_its_downloads_and_registration(project_dir, catalog_root):
    kind = catalog_layout.SEMANTIC_MODELS_DIR
    home = project_records.project_home(catalog_root, kind, MODEL_PROJECT)
    downloads = _downloads(kind, MODEL_PROJECT, home)
    downloads.mkdir(parents=True)
    (downloads / "outcome.json").write_text("{}")
    held = _registered(catalog_root, kind, MODEL_PROJECT)
    requirement.register_project(held, kind, OTHER)
    with pytest.raises(ProjectError, match="holds files written for it") as refused:
        remove_project.run(MODEL_PROJECT)
    assert str(project_dir / "model.yaml") in str(refused.value).splitlines() and home.is_dir()
    result = remove_project.run(MODEL_PROJECT, force=True)
    assert result == {"project": MODEL_PROJECT, "removed": [str(home), str(downloads)], "requirements": [held.name]}
    assert not home.exists() and not downloads.exists()
    assert requirement.projects_of(held)[kind] == [OTHER]


def test_a_project_whose_files_are_outside_the_catalog_keeps_that_folder(catalog_root, tmp_path):
    kind = catalog_layout.SEMANTIC_MODELS_DIR
    folder = make_project(catalog_root, kind, MODEL_PROJECT, f"name: Shop\nworkspace: {WORKSPACE}\n", tmp_path / "work")
    (folder / "model.yaml").write_text("name: Shop\n")
    home = project_records.project_home(catalog_root, kind, MODEL_PROJECT)
    assert remove_project.run(MODEL_PROJECT) == {"project": MODEL_PROJECT, "removed": [str(home)], "kept": str(folder)}
    assert not home.exists() and (folder / "model.yaml").is_file()


def test_recorded_deployed_items_are_refused_and_nothing_is_removed(project_dir, catalog_root):
    state.record(opening.open_project(project_dir), "semantic_model", name="Shop", workspace_id=WORKSPACE, item_id=OTHER, deployed_at="2026-01-01T00:00:00Z")
    with pytest.raises(ProjectError, match="still has deployed items recorded") as refused:
        remove_project.run(MODEL_PROJECT, force=True)
    assert f"semantic_model Shop ({OTHER})" in str(refused.value).splitlines() and project_dir.is_dir()


def test_a_step_of_an_unfinished_run_is_refused(project_dir, catalog_root):
    kind = catalog_layout.SEMANTIC_MODELS_DIR
    home = project_records.project_home(catalog_root, kind, MODEL_PROJECT)
    keys = layout.names()["run"]
    steps = [
        {keys["step"]: 1, keys["tool"]: "deploy_item", keys["settled"]: False},
        {keys["step"]: 2, keys["tool"]: "read_model", keys["settled"]: True},
    ]
    record = layout.run_file(layout.project_subject(kind, MODEL_PROJECT, home / project.WORK_DIR))
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({keys["finished"]: False, keys["steps"]: steps}))
    with pytest.raises(ProjectError, match="still working on") as refused:
        remove_project.run(MODEL_PROJECT, force=True)
    assert "step 1: deploy_item" in str(refused.value).splitlines() and "read_model" not in str(refused.value)
    assert project_dir.is_dir()


def test_a_model_project_a_report_project_names_is_refused(project_dir, catalog_root):
    make_project(
        catalog_root,
        catalog_layout.INTERACTIVE_REPORTS_DIR,
        REPORT_PROJECT,
        f"name: R\nworkspace: {WORKSPACE}\nmodel: {OTHER}\nmodel_project: {MODEL_PROJECT}\n",
    )
    with pytest.raises(ProjectError, match="report projects name model project") as refused:
        remove_project.run(MODEL_PROJECT, force=True)
    assert REPORT_PROJECT in str(refused.value).splitlines() and project_dir.is_dir()


def test_a_report_project_is_removed_with_force(report_dir, catalog_root):
    home = project_records.project_home(catalog_root, catalog_layout.INTERACTIVE_REPORTS_DIR, REPORT_PROJECT)
    assert remove_project.run(REPORT_PROJECT, force=True) == {"project": REPORT_PROJECT, "removed": [str(home)]}
    assert not home.exists()


def test_an_unknown_project_is_refused_naming_where_it_looked(catalog_root):
    with pytest.raises(ProjectError, match="no project") as refused:
        remove_project.run(OTHER)
    assert str(project_records.project_home(catalog_root, catalog_layout.SEMANTIC_MODELS_DIR, OTHER)) in str(refused.value).splitlines()
