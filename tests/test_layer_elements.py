import json

import pytest
from PIL import Image, ImageDraw
from visual_test_support import staged_visual

from spotultra.commands.design.example import arrangement as example_arrangement
from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import state as example_state
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.design import elements, rendering
from spotultra.errors import ProjectError

PAGE = (242, 243, 247)
BUTTONS = [[40, 60, 140, 100], [160, 60, 260, 100], [280, 60, 380, 100]]
ROW = (30, 50, 400, 110)


def _report() -> Image.Image:
    image = Image.new("RGB", (640, 400), PAGE)
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 40, 619, 359), fill=(255, 255, 255))
    draw.rectangle((40, 60, 139, 99), fill=(88, 130, 251))
    draw.rectangle((160, 60, 259, 99), outline=(200, 200, 200))
    draw.rectangle((280, 60, 379, 99), outline=(200, 200, 200))
    draw.rectangle((195, 75, 224, 84), fill=(40, 40, 40))
    return image


def _staged(catalog_root, tmp_path, monkeypatch) -> str:
    monkeypatch.chdir(catalog_root)
    shared = tmp_path / "report.png"
    _report().save(shared)
    identity = example.run(None, None, str(shared), None, None)["example"]
    example.run(identity, "canvas", None, "0,0,640,400", None)
    example.run(identity, "background", None, None, None)
    example.run(identity, "layers", None, None, None)
    return identity


def _controls(catalog_root, identity: str) -> list[dict]:
    stage = catalog_examples.example_stage(catalog_root, identity)
    return json.loads((stage / example_staging.STAGE_FILE).read_text())["targets"]["canvas-controls"]["elements"]


def _boxes(recorded: list[dict]) -> list[list[int]]:
    return [element["box"] for item in recorded for element in item["items"]]


def _interpret_controls(root, identity):
    chosen = [
        {
            "box": box,
            "items": [
                {
                    "id": f"button_{index}",
                    "kind": "button",
                    "box": box,
                    "radius": 0,
                    "shadow": False,
                    "state": "normal",
                    "label": None,
                    "icon": {"name": "blank", "box": box, "size": 1, "placement": "custom", "weight": 0},
                    "action": {"intent": "reference", "binding": None},
                }
            ],
        }
        for index, box in enumerate(_boxes(_controls(root, identity)))
    ]
    example.run(identity, "layers", None, None, "controls", design=json.dumps(chosen))


def test_elements_on_a_panel_are_measured_against_the_panel_around_the_region():
    canvas = _report()
    layer = rendering.render(canvas, [ROW], [])
    found = elements.measured(canvas, Image.new("RGB", canvas.size, PAGE), layer, ROW)

    assert found["backing"] == {"reference": "surround", "colour": "#FFFFFF"}
    assert sorted(found["boxes"]) == BUTTONS and found["found"] == 3


def test_a_region_on_the_canvas_is_measured_against_the_background():
    canvas = _report()
    region = (10, 30, 630, 370)
    layer = rendering.render(canvas, [region], [])
    found = elements.measured(canvas, Image.new("RGB", canvas.size, PAGE), layer, region)

    assert found["backing"] == {"reference": "background"}
    assert found["boxes"] == [[20, 40, 620, 360]]


def test_transparent_parts_of_a_layer_hold_no_elements():
    canvas = _report()
    layer = rendering.render(canvas, [ROW], [(30, 50, 150, 110)])
    found = elements.measured(canvas, Image.new("RGB", canvas.size, PAGE), layer, ROW)

    assert sorted(found["boxes"]) == BUTTONS[1:]


def test_a_written_layer_records_its_measured_elements_in_reading_order(catalog_root, tmp_path, monkeypatch):
    identity = _staged(catalog_root, tmp_path, monkeypatch)
    result = example.run(identity, "layers", None, "30,50,400,110", "controls")
    recorded = _controls(catalog_root, identity)

    assert result["elements"]["canvas-controls"] == recorded
    assert [{key: value for key, value in item.items() if key != "items"} for item in recorded] == [
        {"region": list(ROW), "chosen": False, "backing": {"reference": "surround", "colour": "#FFFFFF"}, "found": 3}
    ]
    assert recorded[0]["items"] == [
        {"box": BUTTONS[0], "fill": "#5882FB", "around": "#FFFFFF", "parts": []},
        {
            "box": BUTTONS[1],
            "fill": "#FFFFFF",
            "around": "#FFFFFF",
            "outline": "#C8C8C8",
            "ink": "#282828",
            "parts": [{"box": [195, 75, 225, 85], "fill": "#282828", "around": "#FFFFFF"}],
        },
        {"box": BUTTONS[2], "fill": "#FFFFFF", "around": "#FFFFFF", "outline": "#C8C8C8", "parts": []},
    ]
    assert example.run(identity, "measure", None, None, "controls")["elements"] == recorded


def test_chosen_elements_replace_the_measured_ones_and_stay_until_the_region_changes(catalog_root, tmp_path, monkeypatch):
    identity = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "layers", None, "30,50,400,110", "controls")
    chosen = [[160, 60, 380, 100], [40, 60, 140, 100]]
    example.run(identity, "layers", None, None, "controls", chosen_elements=json.dumps(chosen))
    recorded = _controls(catalog_root, identity)
    assert [item["chosen"] for item in recorded] == [True] and _boxes(recorded) == [chosen[1], chosen[0]]
    assert recorded[0]["items"][0]["fill"] == "#5882FB" and "backing" not in recorded[0]

    example.run(identity, "layers", None, None, "controls", exclude="390,50,400,110")
    example.run(identity, "render", None, None, None)
    assert _controls(catalog_root, identity) == recorded

    example.run(identity, "layers", None, "30,50,270,110", "controls")
    measured = _controls(catalog_root, identity)
    assert measured[0]["chosen"] is False and _boxes(measured) == BUTTONS[:2]


def test_an_element_outside_the_layers_regions_is_refused(catalog_root, tmp_path, monkeypatch):
    identity = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "layers", None, "30,50,400,110", "controls")
    before = _controls(catalog_root, identity)

    with pytest.raises(ProjectError, match="outside this layer's regions"):
        example.run(identity, "layers", None, None, "controls", chosen_elements="[[40,60,140,200]]")
    assert _controls(catalog_root, identity) == before


def test_elements_need_a_captured_layer(catalog_root, tmp_path, monkeypatch):
    identity = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "layers", None, "none", "figures")

    with pytest.raises(ProjectError, match="set its regions before its elements"):
        example.run(identity, "layers", None, None, "figures", chosen_elements="[[40,60,140,100]]")
    with pytest.raises(ProjectError, match="--elements requires"):
        example.run(identity, "measure", None, None, "controls", chosen_elements="[]")


def test_a_reviewed_example_arranges_one_slot_for_each_element(catalog_root, tmp_path, monkeypatch):
    identity = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "layers", None, "30,50,400,110", "controls")
    example.run(identity, "layers", None, "10,30,630,370", "chart-area")
    for absent in ("header", "navigation", "figures", "slicers"):
        example.run(identity, "layers", None, "none", absent)
    _interpret_controls(catalog_root, identity)
    panels = example.run(identity, "measure", None, None, "chart-area")["elements"]
    example.run(identity, "layers", None, None, "chart-area", design=json.dumps([staged_visual(item["box"]) for region in panels for item in region["items"]]))
    example.run(identity, "review", None, None, None)
    found = example_arrangement.arrangement(catalog_root, identity)

    assert found["regions"] == {"visual": [(20, 40, 620, 360)], "control": [tuple(box) for box in BUTTONS]}


def test_an_example_reviewed_without_elements_is_refused_for_a_template(catalog_root, tmp_path, monkeypatch):
    identity = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "layers", None, "30,50,400,110", "controls")
    for absent in ("header", "navigation", "figures", "slicers", "chart-area"):
        example.run(identity, "layers", None, "none", absent)
    _interpret_controls(catalog_root, identity)
    example.run(identity, "review", None, None, None)
    path = catalog_examples.example_stage(catalog_root, identity) / example_staging.STAGE_FILE
    record = json.loads(path.read_text())
    del record["targets"]["canvas-controls"]["elements"]
    path.write_text(json.dumps(record))

    with pytest.raises(ProjectError, match=r"records no elements for these layers; .* review again:\ncanvas-controls"):
        example_arrangement.arrangement(catalog_root, identity)


def test_the_parts_inside_an_element_are_measured_against_its_fill_without_its_frame():
    canvas = Image.new("RGB", (640, 400), PAGE)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((20, 40, 619, 139), fill=(255, 255, 255), outline=(210, 210, 210))
    tiles = [[40 + 70 * index, 70, 100 + 70 * index, 110] for index in range(4)]
    for left, top, right, bottom in tiles[:3]:
        draw.rectangle((left, top, right - 1, bottom - 1), outline=(200, 200, 200))
    draw.rectangle((tiles[3][0], tiles[3][1], tiles[3][2] - 1, tiles[3][3] - 1), fill=(88, 130, 251))
    panel = (20, 40, 620, 140)
    layer = rendering.render(canvas, [panel], [])

    assert sorted(elements.parts(canvas, layer, panel)) == tiles
    assert elements.look(canvas, panel) == {"fill": "#FFFFFF", "around": "#F2F3F7", "outline": "#D2D2D2", "ink": "#5882FB"}
    assert elements.look(canvas, tuple(tiles[0])) == {"fill": "#FFFFFF", "around": "#FFFFFF", "outline": "#C8C8C8"}
    assert elements.look(canvas, tuple(tiles[3])) == {"fill": "#5882FB", "around": "#FFFFFF"}


def test_the_marks_of_a_chart_are_its_solid_colours_not_its_lettering_or_lines():
    canvas = Image.new("RGB", (640, 400), PAGE)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((20, 40, 619, 359), fill=(255, 255, 255))
    draw.rectangle((60, 120, 139, 319), fill=(64, 116, 163))
    draw.rectangle((180, 220, 219, 319), fill=(48, 87, 123))
    draw.line((40, 330, 600, 330), fill=(120, 120, 120), width=1)
    draw.rectangle((300, 60, 420, 62), fill=(40, 40, 40))
    panel = (20, 40, 620, 360)
    layer = rendering.render(canvas, [panel], [])
    found = elements.marks(canvas, layer, panel)

    assert [mark["colour"] for mark in found] == ["#4074A3", "#30577B"]
    assert found[0]["share"] > found[1]["share"] and round(sum(mark["share"] for mark in found), 2) == 1.0


def test_the_header_names_its_title_and_subtitle_from_its_elements_before_review(catalog_root, tmp_path, monkeypatch):
    identity = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "layers", None, "30,50,400,110", "header")
    for absent in ("navigation", "figures", "slicers", "chart-area", "controls"):
        example.run(identity, "layers", None, "none", absent)

    assert example_state.state(catalog_root, identity)["unnamed"] == ["header (title, subtitle)"]
    with pytest.raises(ProjectError, match="review comes after naming"):
        example.run(identity, "review", None, None, None)
    refused = (
        ('{"title": null}', "states every name"),
        ('{"title": [0, 0, 10, 10], "subtitle": null}', "is not one of"),
        (json.dumps({"title": BUTTONS[0], "subtitle": BUTTONS[0]}), "one element takes one name"),
    )
    for wrong, refusal in refused:
        with pytest.raises(ProjectError, match=refusal):
            example.run(identity, "layers", None, None, "header", names=wrong)
    example.run(identity, "layers", None, None, "header", names=json.dumps({"title": BUTTONS[0], "subtitle": None}))
    typography = {"fontFamily": "Arial, sans-serif", "fontSize": "18pt", "fontWeight": "normal", "transform": "none", "character_spacing": ""}
    example.run(identity, "layers", None, None, "header", typography=json.dumps({"title": typography}))
    with pytest.raises(ProjectError, match="design choices: these are not yet stated; use `layers --layer <layer> --design '<JSON>'`:\nheader"):
        example.run(identity, "review", None, None, None)
    artwork = [
        {
            "box": box,
            "surface": {"background": None, "border": None, "radius": 0},
            "items": [{"id": f"artwork_{index}", "kind": "image", "box": box, "logo": False}],
        }
        for index, box in enumerate(BUTTONS[1:])
    ]
    example.run(identity, "layers", None, None, "header", design=json.dumps(artwork))
    example.run(identity, "review", None, None, None)
    found = example_arrangement.arrangement(catalog_root, identity)
    stage = json.loads((catalog_examples.example_stage(catalog_root, identity) / example_staging.STAGE_FILE).read_text())
    titled = next(element for element in stage["targets"]["canvas-header"]["elements"][0]["items"] if element["box"] == BUTTONS[0])

    assert found["regions"] == {"title": [(40, 60, 160, 110)], "header": [tuple(box) for box in BUTTONS[1:]]}
    assert len(found["headers"]) == 2 and len([name for name in found["assets"] if name.startswith("header-")]) == 2
    assert found["text_runs"]["page_title"] == {"fontStyle": "normal", "textDecoration": "none", **typography} | (
        {"color": titled["ink"]} if titled.get("ink") else {}
    )


def test_a_name_whose_element_changes_is_stated_again(catalog_root, tmp_path, monkeypatch):
    identity = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "layers", None, "30,50,400,110", "header")
    example.run(identity, "layers", None, None, "header", names=json.dumps({"title": BUTTONS[0], "subtitle": None}))
    example.run(identity, "layers", None, None, "header", chosen_elements=json.dumps(BUTTONS[1:]))

    assert example_state.state(catalog_root, identity)["unnamed"] == ["header (title)"]
