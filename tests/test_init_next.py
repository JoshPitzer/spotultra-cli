import os

import pytest
from catalog_test_support import WORKSPACE

from spotultra.commands.develop.init import command as init_cmd
from spotultra.commands.requirements import datasource as datasource_cmd
from spotultra.commands.requirements import requirement as requirement_cmd
from spotultra.core import project, raw, requirement
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.project import MODEL_FILE, is_guid
from spotultra.errors import ProjectError
from spotultra.exchange import layout

TEMPLATE = "adls-csv"
PARAMS = ["SourceUrl=https://a.example/c"]


def _told() -> dict:
    return layout.texts()["init"]


def _last(text: str) -> str:
    return text.splitlines()[-1]


def test_init_without_a_model_points_to_discover_with_the_check_alternative(workbench):
    text = init_cmd.run(str(workbench / "p"), False, TEMPLATE, PARAMS, WORKSPACE)
    assert _last(text) == _told()["next"].format(model=MODEL_FILE)
    assert "`spotultra discover`" in _last(text) and "`spotultra check`" in _last(text) and MODEL_FILE in _last(text)


def test_init_onto_a_folder_with_a_model_points_to_check(workbench):
    folder = workbench / "p"
    folder.mkdir(parents=True)
    (folder / MODEL_FILE).write_text("name: Shop\n")
    text = init_cmd.run(str(folder), False, TEMPLATE, PARAMS, WORKSPACE)
    assert _last(text) == _told()["next_model"].format(path=folder.resolve() / MODEL_FILE)
    assert _last(text).startswith("next: `spotultra check`")


def test_init_with_force_keeps_pointing_to_check_while_the_model_is_there(workbench):
    folder = workbench / "p"
    init_cmd.run(str(folder), False, TEMPLATE, PARAMS, WORKSPACE)
    (folder / MODEL_FILE).write_text("name: Shop\n")
    text = init_cmd.run(str(folder), False, TEMPLATE, PARAMS, WORKSPACE, force=True)
    assert _last(text) == _told()["next_model"].format(path=folder.resolve() / MODEL_FILE)


def test_init_with_a_requirement_keeps_the_catalog_next_step(workbench, tmp_path):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    rid = requirement_cmd.run("new", None, None, None, "CRM Sales", [crm])["requirement"]
    doc = tmp_path / "br.md"
    doc.write_text("# CRM Sales Analytics\n\nPipeline by stage.\n")
    requirement_cmd.run("add", rid, str(doc), None)
    text = init_cmd.run(None, True, TEMPLATE, PARAMS, WORKSPACE, requirement_ref=rid)
    assert _last(text) == _told()["next_requirement"]


def test_one_authorization_at_init_covers_every_project_of_the_requirement(workbench, tmp_path):
    from spotultra.commands.shared.session import authorization, opening

    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    rid = requirement_cmd.run("new", None, None, None, "CRM Sales", [crm])["requirement"]
    init_cmd.run(str(tmp_path / "work"), False, TEMPLATE, PARAMS, WORKSPACE, requirement_ref=rid, authorized=True)
    model = "00000000-0000-4000-8000-0000000000b1"
    init_cmd.run(None, False, None, [], WORKSPACE, model=model, requirement_ref=rid)
    for folder in ("semantic-models/CRM Sales", "interactive-reports/CRM Sales"):
        held = authorization.project_authorization(opening.open_project(tmp_path / "work" / folder))
        assert held.held(WORKSPACE) and not held.held("00000000-0000-4000-8000-0000000000b2")


def test_the_requirement_keeps_where_its_projects_are_developed(workbench, tmp_path):
    import pytest

    from spotultra.errors import ProjectError

    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    rid = requirement_cmd.run("new", None, None, None, "CRM Sales", [crm])["requirement"]
    model = "00000000-0000-4000-8000-0000000000b1"
    with pytest.raises(ProjectError, match="where the requirement's projects go"):
        init_cmd.run(None, False, None, [], WORKSPACE, model=model, requirement_ref=rid)
    init_cmd.run(None, True, TEMPLATE, PARAMS, WORKSPACE, requirement_ref=rid)
    text = init_cmd.run(None, False, None, [], WORKSPACE, model=model, requirement_ref=rid)
    assert os.path.join(catalog_layout.PROJECTS_DIR, catalog_layout.INTERACTIVE_REPORTS_DIR, "") in text


def test_init_for_a_requirement_without_a_name_refuses_instead_of_using_the_folder_name(catalog_root, workbench, tmp_path):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    rid = requirement_cmd.run("new", None, None, None, "CRM Sales", [crm])["requirement"]
    name_key = layout.names()["requirement_record"]["name"]
    record = requirement.locate(catalog_root, rid) / requirement.RECORD_FILE
    nameless = {key: value for key, value in requirement.record(record.parent).items() if key != name_key}
    raw.write_json(record, nameless)
    with pytest.raises(ProjectError, match="has no name"):
        init_cmd.run(str(tmp_path / "work"), False, TEMPLATE, PARAMS, WORKSPACE, requirement_ref=rid)
    assert not (tmp_path / "work").exists()
    text = init_cmd.run(str(tmp_path / "work"), False, TEMPLATE, PARAMS, WORKSPACE, name="Named", requirement_ref=rid)
    assert "Named" in text


def test_init_in_the_catalog_without_a_requirement_names_the_project_by_its_guid(workbench):
    init_cmd.run(None, True, TEMPLATE, PARAMS, WORKSPACE)
    (folder,) = [path for path in workbench.iterdir() if path.is_dir()]
    assert project.load(folder).name == folder.name
    assert is_guid(folder.name)
