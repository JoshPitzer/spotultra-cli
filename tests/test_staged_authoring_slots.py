import json
from copy import deepcopy
from pathlib import Path

import pytest
import yaml
from pbip_test_support import published_tree
from PIL import Image, ImageDraw
from visual_test_support import staged_visual

from spotultra.cli import app
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import state as example_state
from spotultra.commands.design.example.visuals import checks as visual_checks
from spotultra.commands.design.example.visuals import design as visual_design
from spotultra.commands.design.example.visuals import styles as visual_styles
from spotultra.commands.design.templates.library import loading as library_loading
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import templates as catalog_templates
from spotultra.core.report import slots, writer

PANEL = [20, 40, 380, 240]
APPEARANCE = {
    "labels": {"fontFamily": "Consolas", "fontSize": 17, "color": "#7A1020"},
    "container_background": {"color": "#EADBC8"},
}


def _cli(capsys, *args):
    app.main([*args, "--json"])
    output = capsys.readouterr()
    assert output.err == ""
    return json.loads(output.out)


def _choice(appearance=None):
    chosen = staged_visual(PANEL, "plain")
    chosen["visual"] = "gauge"
    if appearance is not None:
        chosen["appearance"] = deepcopy(appearance)
    return chosen


def _stage(catalog_root, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    image = Image.new("RGB", (400, 260), "#E4E8EE")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 40, 379, 239), fill="#FFFFFF")
    draw.arc((60, 70, 340, 220), 180, 360, fill="#114477", width=18)
    source = tmp_path / "reference.png"
    image.save(source)
    identity = _cli(capsys, "example", "--file", str(source))["example"]
    _cli(capsys, "example", identity, "canvas", "--box", "0,0,400,260")
    _cli(capsys, "example", identity, "background", "--colour", "#E4E8EE")
    for name in ("header", "navigation", "figures", "slicers", "controls"):
        _cli(capsys, "example", identity, "layers", "--layer", name, "--box", "none")
    _cli(capsys, "example", identity, "layers", "--layer", "chart-area", "--regions", json.dumps([PANEL]))
    _cli(capsys, "example", identity, "layers", "--layer", "chart-area", "--elements", json.dumps([PANEL]))
    return identity, source


def _design(capsys, identity, appearance):
    return _cli(capsys, "example", identity, "layers", "--layer", "chart-area", "--design", json.dumps([_choice(appearance)]))


def _properties(style, group):
    return next(item["properties"] for item in style[group] if not item.get("selector"))


def test_plain_visual_named_appearance_flows_from_cli_stage_through_template_and_native_render(catalog_root, tmp_path, monkeypatch, capsys):
    identity, source = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    original = source.read_bytes()
    state = _design(capsys, identity, APPEARANCE)
    assert state["undecided"] == []
    stage = catalog_examples.example_stage(catalog_root, identity)
    record = example_staging.manifest(stage)["targets"]["canvas-chart-area"]
    assert record["design"][0]["appearance"] == APPEARANCE
    compiled = record["visual_styles"][0]["style"]
    assert _properties(compiled["objects"], "labels") == {"fontFamily": "Consolas", "fontSize": 17, "color": {"solid": "#7A1020"}}
    assert _properties(compiled["container"], "background")["color"] == {"solid": "#EADBC8"}
    _cli(capsys, "example", identity, "review")
    made = _cli(capsys, "report-template", "new", "--name", "Named native appearance", "--example", identity)
    template = settings.report_template_in(catalog_templates.locate_report_template(catalog_root, made["report_template"]))
    saved = next(slot for slot in template["layout"]["slots"] if slot["role"] == "visual")
    assert saved["visual"]["objects"] == compiled["objects"]
    model, bound = library_loading.load(catalog_root)
    library = preview_assembly.template_library(template, bound)
    spec = preview_assembly.composed({"name": "Proof", "pages": [{"name": "Overview"}]}, slots.read(library["layout"]["slots"]), bound)
    result = writer.write(spec, model, tmp_path / "out", library, "powerbi://example/Test", outline=True)
    natives = [json.loads(path.read_text())["visual"] for path in published_tree(result["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]
    native = next(item for item in natives if item["visualType"] == "gauge")
    assert _properties(native["objects"], "labels")["fontFamily"]["expr"]["Literal"]["Value"] == "'Consolas'"
    assert _properties(native["objects"], "labels")["fontSize"]["expr"]["Literal"]["Value"] == "17D"
    assert _properties(native["objects"], "labels")["color"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'#7A1020'"
    assert native["query"]["queryState"]["Y"]["projections"][0]["field"]["Measure"]["Property"] == "Revenue"
    assert source.read_bytes() == original and result["warnings"] == []


def test_invalid_named_appearance_is_refused_before_staged_files_change(catalog_root, tmp_path, monkeypatch, capsys):
    identity, _ = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    stage = catalog_examples.example_stage(catalog_root, identity)
    before = {path: path.read_bytes() for path in stage.rglob("*") if path.is_file()}
    invalid = [
        {"missing": {}},
        {"labels": {"missing": True}},
        {"labels": {"fontSize": "large"}},
        {"labels": {"color": {"expr": {"Measure": {"Property": "Other"}}}}},
        {"placement": {"width": 100}},
        {"container_drop_shadow": {"show": True}},
    ]
    for appearance in invalid:
        with pytest.raises(SystemExit) as error:
            app.main(["example", identity, "layers", "--layer", "chart-area", "--design", json.dumps([_choice(appearance)]), "--json"])
        assert error.value.code == 2
        assert "appearance" in capsys.readouterr().err
        assert {path: path.read_bytes() for path in stage.rglob("*") if path.is_file()} == before


def test_used_yaml_slot_change_invalidates_review_and_render_refreshes_saved_native_style(catalog_root, tmp_path, monkeypatch, capsys):
    identity, _ = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    _design(capsys, identity, APPEARANCE)
    _cli(capsys, "example", identity, "review")
    stage = catalog_examples.example_stage(catalog_root, identity)
    before = example_staging.manifest(stage)["targets"]["canvas-chart-area"]["visual_styles_source"]
    index = catalog_content.visual_authoring_dir(catalog_root) / Path(catalog_layout.VISUAL_AUTHORING_FILE).name
    filename = yaml.safe_load(index.read_text())["visuals"]["gauge"]
    path = index.parent / filename
    data = yaml.safe_load(path.read_text())
    data["slots"]["labels"]["label"] = "Changed data-label capability"
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    assert example_state.state(catalog_root, identity)["undecided"] == ["chart-area"]
    with pytest.raises(SystemExit):
        app.main(["example", identity, "review", "--json"])
    assert "design choices" in capsys.readouterr().err
    state = _cli(capsys, "example", identity, "render")
    assert state["undecided"] == []
    after = example_staging.manifest(stage)["targets"]["canvas-chart-area"]["visual_styles_source"]
    assert before != after
    assert _cli(capsys, "example", identity, "review")["reviewed"]


def test_omitted_or_empty_named_appearance_has_the_same_capability_aware_compilation_and_fingerprint(catalog_root):
    registry = library_loading.load(catalog_root)[1].registry
    definitions = catalog_content.read_visual_authoring(catalog_content.visual_authoring_dir(catalog_root).parent)
    entry = {"status": "captured", "elements": [{"region": [0, 0, 400, 260], "items": [{"box": PANEL}]}], "design": [_choice()]}
    image = Image.new("RGBA", (400, 260), "#FFFFFF")
    before = visual_styles.materialize(entry, image, registry)
    assert visual_styles.materialize(entry, image, registry, definitions) == before
    fingerprint = visual_checks.fingerprint(entry, registry, definitions)
    assert fingerprint != visual_checks.fingerprint(entry)
    empty = visual_design.validate(entry, [_choice({})], registry, definitions)
    assert empty == entry["design"]
    assert visual_checks.fingerprint({**entry, "design": empty}, registry, definitions) == fingerprint
    changed = deepcopy(definitions)
    changed["gauge"]["slots"]["labels"]["native_properties"].append("additional_property")
    assert visual_checks.fingerprint(entry, registry, changed) != fingerprint
