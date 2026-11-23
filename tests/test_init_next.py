from conftest import WORKSPACE

from spotultra.commands.develop import init as init_cmd
from spotultra.commands.requirements import datasource as datasource_cmd
from spotultra.commands.requirements import requirement as requirement_cmd
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.project import MODEL_FILE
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
    root = catalog_roots.catalog_root()
    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    doc = tmp_path / "br.md"
    doc.write_text("# CRM Sales Analytics\n\nPipeline by stage.\n")
    sha = requirement_cmd.run("add", rid, str(doc), None)["sha256"]
    extracted = root / catalog_layout.REQUIREMENTS_DIR / rid / "extracted"
    (extracted / "overview" / "overview.yaml").write_text(f"- {{id: OV1, field: name, text: CRM Sales, sources: [{{sha256: {sha}}}]}}\n")
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    (extracted / "sources" / "sources.yaml").write_text(f"- {{id: SRC1, data_source: {crm}, text: The CRM., sources: [{{sha256: {sha}}}]}}\n")
    requirement_cmd.run("check", rid, None, None)
    text = init_cmd.run(None, True, TEMPLATE, PARAMS, WORKSPACE, requirement_ref=rid)
    assert _last(text) == _told()["next_requirement"]
