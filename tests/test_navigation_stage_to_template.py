import json

import pytest
from PIL import Image, ImageDraw
from visual_test_support import staged_text

from spotultra import config
from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import navigation as example_navigation
from spotultra.commands.design.example import state as example_state
from spotultra.commands.design.templates import report_template
from spotultra.core import settings
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import templates as catalog_templates
from spotultra.errors import ProjectError

VIEWS = config.data("example", "records.yaml")["stage_files"]["navigation"]


def _capture(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    boxes = [[30, 45, 58, 54], [33, 105, 55, 114]]
    active = [0, 20, 90, 80]
    image = Image.new("RGB", (360, 240), "#EFF2F5")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 89, 239), fill="#627486")
    draw.rounded_rectangle((0, 20, 89, 79), radius=12, fill="#F8F9FA")
    for box in boxes:
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="#101010")
    path = tmp_path / "rail.png"
    image.save(path)
    identity = example.run(None, None, str(path), None, None)["example"]
    example.run(identity, "canvas", None, "0,0,360,240", None)
    surfaces = [{"box": [0, 0, 90, 240], "colour": "#627486"}, {"box": active, "colour": "#F8F9FA", "radius": 12}]
    example.run(identity, "background", None, None, None, colour="#EFF2F5", surfaces=[json.dumps(surface) for surface in surfaces])
    for layer in ("header", "slicers", "figures", "chart-area", "controls"):
        example.run(identity, "layers", None, "none", layer)
    example.run(identity, "layers", None, None, "navigation", regions=json.dumps(boxes))
    example.run(identity, "layers", None, None, "navigation", chosen_elements=json.dumps(boxes))
    first, second = [[0, 20, 90, 80], [0, 80, 90, 140]]
    design = {
        "items": [
            {"element": b, "box": outer, "label": {**staged_text(b), "alignment": "center"}, "icon": None, "state": state}
            for b, outer, state in zip(boxes, (first, second), ("selected", "normal"), strict=True)
        ],
        "states": {state: {"fill": None, "ink": "#111111", "outline": None, "radius": 0} for state in ("normal", "selected")},
        "surface": {"box": first, "sample": [0, 160, 12, 172]},
    }
    return identity, design


def test_reviewed_active_decoration_moves_with_item_and_neutral_rail_is_promoted(catalog_root, tmp_path, monkeypatch):
    identity, design = _capture(catalog_root, tmp_path, monkeypatch)
    result = example.run(identity, "layers", None, None, "navigation", design=json.dumps(design))
    stage = catalog_examples.example_stage(catalog_root, identity)
    assert len(result["design_choices"]["navigation"]["state_views"]) == 4
    assert result["undecided"] == []
    with Image.open(stage / VIEWS["first_view"]) as first, Image.open(stage / VIEWS["next_view"]) as second:
        assert first.getpixel((25, 12)) != second.getpixel((25, 12))
        assert first.getpixel((25, 72)) == second.getpixel((25, 12))
        assert second.getpixel((25, 72)) == first.getpixel((25, 12))
    example.run(identity, "review", None, None, None)
    made = report_template.run("new", None, name="Movable rail", staged=identity)
    folder = catalog_templates.locate_report_template(catalog_root, made["report_template"])
    tpl = settings.report_template_in(folder)
    assert tpl["layout"]["canvas"]["background"]["image"] == VIEWS["neutral"]
    items = [slot for slot in tpl["layout"]["slots"] if slot["role"] == "navigation"]
    assert [(s["x"], s["y"], s["width"], s["height"]) for s in items] == [(0, 20, 90, 60), (0, 80, 90, 60)]
    assert all(i["navigation"]["selected_asset"] == VIEWS["marker"] for i in items)
    with Image.open(folder / catalog_layout.ASSETS_DIR / VIEWS["neutral"]) as neutral:
        assert neutral.getpixel((25, 32)) == neutral.getpixel((25, 92))
    assert (folder / catalog_layout.ASSETS_DIR / VIEWS["marker"]).read_bytes() == (stage / VIEWS["marker"]).read_bytes()
    (stage / VIEWS["next_view"]).unlink()
    assert "navigation" in example_state.state(catalog_root, identity)["undecided"]
    with pytest.raises(ProjectError, match="design choices"):
        report_template.run("new", None, name="Missing view", staged=identity)
    example.run(identity, "render", None, None, None)
    assert example.run(identity, "review", None, None, None)["reviewed"]


@pytest.mark.parametrize("vertical", [False, True])
def test_measure_alignment_uses_cross_axis_backing_limits_and_midpoints(vertical):
    def box(a, b, c, d):
        return [a, b, c, d] if vertical else [b, a, d, c]

    background = Image.new("RGB", (300, 300), "#FFFFFF")
    backing = box(10, 0, 110, 300)
    ImageDraw.Draw(background).rectangle([*backing[:2], backing[2] - 1, backing[3] - 1], fill="#BBBBBB")
    boxes = [box(31, 44, 62, 56), box(41, 84, 53, 96), box(36, 124, 64, 136)]
    entry = {"elements": [{"items": [{"box": b} for b in boxes]}]}
    measured = example_navigation.measured_bounds(entry, background)
    assert measured["orientation"] == ("vertical" if vertical else "horizontal")
    assert [item["box"] for item in measured["items"]] == [box(10, 30, 110, 70), box(10, 70, 110, 110), box(10, 110, 110, 150)]
