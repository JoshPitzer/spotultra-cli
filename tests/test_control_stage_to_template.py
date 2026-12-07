import json

import pytest
from pbip_test_support import published_tree
from PIL import Image, ImageDraw
from visual_test_support import template_rules

from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import state as example_state
from spotultra.commands.design.example.controls import checks as control_checks
from spotultra.commands.design.example.controls import styles as control_styles
from spotultra.commands.design.templates import report_template
from spotultra.core import settings
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import templates as catalog_templates
from spotultra.core.model import spec as model_spec
from spotultra.core.report import writer
from spotultra.errors import ProjectError

FONT = {"fontFamily": "Segoe UI, sans-serif", "fontSize": "10pt", "fontWeight": "normal", "transform": "none", "character_spacing": ""}
PARENTS = [[20, 20, 60, 60], [100, 20, 370, 70]]


def _button(identity, box, caption, selected=False):
    return {
        "id": identity,
        "kind": "button",
        "box": box,
        "radius": 3,
        "shadow": False,
        "state": "selected" if selected else "normal",
        "label": {"text": caption, "box": [box[0] + 8, box[1] + 8, box[2] - 8, box[3] - 8], "alignment": "center", "typography": FONT},
        "icon": None,
        "action": {"intent": "select_display", "binding": None},
    }


def _choices():
    return [
        {
            "box": PARENTS[0],
            "items": [
                {
                    "id": "report_help",
                    "kind": "button",
                    "box": PARENTS[0],
                    "radius": 6,
                    "shadow": False,
                    "state": "normal",
                    "label": None,
                    "icon": {"name": "information", "box": [30, 30, 50, 50], "size": 20, "placement": "custom", "weight": 1},
                    "action": {"intent": "information", "binding": None},
                }
            ],
        },
        {
            "box": PARENTS[1],
            "items": [
                {
                    "id": "display_heading",
                    "kind": "text",
                    "box": [105, 30, 170, 60],
                    "radius": 0,
                    "shadow": False,
                    "state": "normal",
                    "label": {"text": "Scope", "box": [110, 38, 160, 52], "alignment": "left", "typography": {**FONT, "fontWeight": "bold"}},
                    "icon": None,
                    "action": None,
                },
                _button("display_north", [180, 25, 260, 65], "North"),
                _button("display_south", [275, 25, 355, 65], "South", True),
            ],
        },
    ]


def _stage(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    canvas = Image.new("RGB", (400, 160), "#F3F4F5")
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((20, 20, 59, 59), radius=6, fill="#335B80")
    draw.rectangle((30, 30, 49, 49), fill="#B5E3F8")
    draw.rectangle((100, 20, 369, 69), fill="#FFFFFF")
    draw.rectangle((110, 38, 159, 51), fill="#1C2D3E")
    for box, fill, ink in (([180, 25, 260, 65], "#FFFFFF", "#31516A"), ([275, 25, 355, 65], "#39556F", "#F0F3F5")):
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=fill)
        draw.rectangle((box[0] + 8, box[1] + 8, box[2] - 9, box[3] - 9), fill=ink)
    path = tmp_path / "controls.png"
    canvas.save(path)
    identity = example.run(None, None, str(path), None, None)["example"]
    example.run(identity, "canvas", None, "0,0,400,160", None)
    example.run(identity, "background", None, None, None, colour="#F3F4F5")
    for layer in ("header", "navigation", "figures", "slicers", "chart-area"):
        example.run(identity, "layers", None, "none", layer)
    example.run(identity, "layers", None, None, "controls", regions=json.dumps(PARENTS))
    example.run(identity, "layers", None, None, "controls", chosen_elements=json.dumps(PARENTS))
    return identity, catalog_examples.example_stage(catalog_root, identity)


def _props(visual, group):
    entries = visual["objects"][group]
    return next((entry["properties"] for entry in entries if entry.get("selector") == {"id": "default"}), entries[0]["properties"])


def test_control_interpretation_is_required_and_invalid_choices_do_not_write(catalog_root, tmp_path, monkeypatch):
    identity, stage = _stage(catalog_root, tmp_path, monkeypatch)
    state = example_state.state(catalog_root, identity)
    assert state["undecided"] == ["controls"] and state["font_stacks"]
    assert len(state["design_choices"]["controls"]["candidates"]) == 2
    with pytest.raises(ProjectError, match="design choices"):
        example.run(identity, "review", None, None, None)
    before = (stage / example_staging.STAGE_FILE).read_bytes()
    with pytest.raises(ProjectError, match="--design"):
        example.run(identity, "layers", None, None, "controls", design="[]")
    assert (stage / example_staging.STAGE_FILE).read_bytes() == before


def test_reviewed_control_image_defines_native_children_without_promotion_interpretation(catalog_root, project_dir, tmp_path, monkeypatch):
    identity, stage = _stage(catalog_root, tmp_path, monkeypatch)
    state = example.run(identity, "layers", None, None, "controls", design=json.dumps(_choices()))
    assert state["undecided"] == []
    saved = example_staging.manifest(stage)["targets"]["canvas-controls"]
    assert control_checks.problems(saved) == []
    assert len(saved["control_visuals"]) == 2 and len(saved["control_visuals"][1]["items"]) == 3
    example.run(identity, "review", None, None, None)

    def no_interpretation(*args, **kwargs):
        pytest.fail("promotion must consume the saved control interpretation")

    monkeypatch.setattr(control_styles, "materialize", no_interpretation)
    made = report_template.run("new", None, name="Interpreted controls", staged=identity)
    template = settings.report_template_in(catalog_templates.locate_report_template(catalog_root, made["report_template"]))
    assert [slot["control"]["items"] for slot in template["layout"]["slots"]] == [item["items"] for item in saved["control_visuals"]]
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    built = writer.write(
        {"name": "Shop Report", "pages": [{"name": "Overview"}]},
        model,
        tmp_path / "out",
        template,
        "powerbi://example/Test",
        "11111111-1111-1111-1111-111111111111",
        outline=True,
    )
    items = sorted(
        (json.loads(path.read_text()) for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")),
        key=lambda item: item["position"]["x"],
    )
    assert len(items) == 4
    info, heading, north, south = (item["visual"] for item in items)
    assert info["visualType"] == "actionButton" and heading["visualType"] == "textbox"
    assert _props(info, "icon")["shapeType"]["expr"]["Literal"]["Value"] == "'information'"
    assert _props(info, "fill")["fillColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'#335B80'"
    assert _props(info, "icon")["lineColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'#B5E3F8'"
    assert [_props(item, "text")["text"]["expr"]["Literal"]["Value"] for item in (north, south)] == ["'North'", "'South'"]
    assert heading["objects"]["general"][0]["properties"]["paragraphs"][0]["textRuns"][0]["value"] == "Scope"
    assert all(
        entry.get("properties", {}).get("text", {}).get("expr", {}).get("Literal", {}).get("Value") != "'control'"
        for item in (info, north, south)
        for entry in item["objects"].get("text", [])
    )


def test_control_rerender_preserves_interpretation_and_stale_output_blocks_promotion(catalog_root, tmp_path, monkeypatch):
    identity, stage = _stage(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "layers", None, None, "controls", design=json.dumps(_choices()))
    before = example_staging.manifest(stage)["targets"]["canvas-controls"]["control_visuals"]
    example.run(identity, "render", None, None, None)
    assert example_staging.manifest(stage)["targets"]["canvas-controls"]["control_visuals"] == before
    example.run(identity, "review", None, None, None)
    record = example_staging.manifest(stage)
    record["targets"]["canvas-controls"]["control_visuals_source"] = "stale"
    example_staging.write(stage, record)
    assert example_state.state(catalog_root, identity)["reviewed"] is None
    with pytest.raises(ProjectError, match="reviewed design choices"):
        report_template.run("new", None, name="Stale controls", staged=identity)
    example.run(identity, "render", None, None, None)
    example.run(identity, "layers", None, None, "controls", chosen_elements=json.dumps([PARENTS[0]]))
    assert example_state.state(catalog_root, identity)["undecided"] == ["controls"]
    assert "control_visuals" not in example_staging.manifest(stage)["targets"]["canvas-controls"]
