import json
from copy import deepcopy

import pytest
from PIL import Image, ImageDraw

from spotultra.commands.design.example import arrangement as example_arrangement
from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import layout as example_layout
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import state as example_state
from spotultra.commands.design.templates import report_template
from spotultra.core import settings
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import templates as catalog_templates
from spotultra.core.report import slots
from spotultra.errors import ProjectError

TITLE = [20, 10, 220, 35]
SUBTITLE = [20, 43, 280, 60]
FONT = {"fontFamily": "Arial, sans-serif", "fontSize": "18pt", "fontWeight": "normal", "transform": "none", "character_spacing": ""}
OVERLAY = "canvas-text-layout.png"


def _staged(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    image = Image.new("RGB", (400, 240), "#263850")
    draw = ImageDraw.Draw(image)
    for box in (TITLE, SUBTITLE, [20, 100, 220, 180], [310, 4, 380, 74]):
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="white")
    source = tmp_path / "reference.png"
    image.save(source)
    identity = example.run(None, None, str(source), None, None)["example"]
    example.run(identity, "canvas", None, "0,0,400,240", None)
    example.run(identity, "background", None, None, None, colour="#263850")
    for layer in ("navigation", "slicers", "chart-area", "controls"):
        example.run(identity, "layers", None, "none", layer)
    example.run(identity, "layers", None, "20,100,220,180", "figures")
    figure = {
        "box": [20, 100, 220, 180],
        "radius": 0,
        "shadow": False,
        "padding": 20,
        "spacing": 0,
        "vertical_alignment": "middle",
        "label_position": "belowValue",
        "label": None,
        "value": {"box": [40, 120, 200, 160], "alignment": "left", "typography": FONT},
    }
    example.run(identity, "layers", None, None, "figures", design=json.dumps([figure]))
    example.run(identity, "layers", None, "10,4,390,74", "header")
    example.run(identity, "layers", None, None, "header", chosen_elements=json.dumps([TITLE, SUBTITLE]))
    example.run(identity, "layers", None, None, "header", names=json.dumps({"title": TITLE, "subtitle": SUBTITLE}))
    result = example.run(identity, "layers", None, None, "header", typography=json.dumps({"title": FONT, "subtitle": {**FONT, "fontSize": "10pt"}}))
    return identity, catalog_examples.example_stage(catalog_root, identity), result


def _cannot_resolve(*args, **kwargs):
    pytest.fail("reading or promoting a stage must not calculate text rooms")


def test_stage_saves_reviewable_rooms_and_promotion_consumes_them_without_resolution(catalog_root, tmp_path, monkeypatch):
    identity, stage, result = _staged(catalog_root, tmp_path, monkeypatch)
    record = example_staging.manifest(stage)
    layout = deepcopy(record["text_layout"])
    named = layout["rooms"]["canvas-header"]
    assert layout["file"] == OVERLAY and OVERLAY in result["wrote"]
    assert named["title"]["element"] == TITLE and named["subtitle"]["element"] == SUBTITLE
    assert named["title"]["box"][3] == named["subtitle"]["box"][1]
    with Image.open(stage / OVERLAY) as overlay:
        assert overlay.size == (400, 240)
    example.run(identity, "review", None, None, None)
    monkeypatch.setattr(slots, "room", _cannot_resolve)
    assert example_state.state(catalog_root, identity)["text_layout"] == layout
    assert example.run(identity, "measure", None, None, "header")["text_layout"] == layout
    example.run(identity, "review", None, None, None)
    arrangement = example_arrangement.arrangement(catalog_root, identity)
    assert arrangement["regions"]["title"] == [example_layout.placed(named["title"])]
    assert arrangement["regions"]["subtitle"] == [example_layout.placed(named["subtitle"])]
    for role, glyphs in (("title", TITLE), ("subtitle", SUBTITLE)):
        left, top, right, bottom = example_layout.placed(named[role])
        assert left == glyphs[0] and named[role]["box"][1] <= top <= glyphs[1] and [right, bottom] == named[role]["box"][2:]
    made = report_template.run("new", None, name="Staged text", staged=identity)
    folder = catalog_templates.locate_report_template(catalog_root, made["report_template"])
    template = settings.report_template_in(folder)
    for slot in template["layout"]["slots"]:
        if slot["role"] in named:
            box = list(example_layout.placed(named[slot["role"]]))
            assert [slot["x"], slot["y"], slot["x"] + slot["width"], slot["y"] + slot["height"]] == box
    assert example_staging.manifest(stage)["text_layout"] == layout


def test_editing_a_non_header_neighbor_refreshes_saved_text_rooms(catalog_root, tmp_path, monkeypatch):
    identity, stage, _ = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "review", None, None, None)
    before = deepcopy(example_staging.manifest(stage)["text_layout"])
    result = example.run(identity, "layers", None, "310,4,380,74", "controls")
    after = example_staging.manifest(stage)["text_layout"]
    assert result["reviewed"] is None and result["text_layout_problems"] == []
    assert after["inputs_sha256"] != before["inputs_sha256"] and OVERLAY in result["wrote"]
    for role in ("title", "subtitle"):
        assert after["rooms"]["canvas-header"][role]["box"][2] < before["rooms"]["canvas-header"][role]["box"][2]
    example.run(identity, "render", None, None, None)
    assert example_staging.manifest(stage)["text_layout"] == after


@pytest.mark.parametrize("defect", ["missing", "stale", "overlay"])
def test_missing_or_stale_staged_geometry_cannot_be_reviewed_or_promoted(catalog_root, tmp_path, monkeypatch, defect):
    identity, stage, _ = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "review", None, None, None)
    record = example_staging.manifest(stage)
    if defect == "missing":
        record.pop("text_layout")
    elif defect == "stale":
        record["text_layout"]["inputs_sha256"] = "stale"
    else:
        (stage / OVERLAY).unlink()
    example_staging.write(stage, record)
    with monkeypatch.context() as reads:
        reads.setattr(slots, "room", _cannot_resolve)
        state = example_state.state(catalog_root, identity)
        assert state["reviewed"] is None and state["text_layout_problems"]
        assert "render" in state["next"]
        with pytest.raises(ProjectError, match="staged text layout"):
            example.run(identity, "review", None, None, None)
        with pytest.raises(ProjectError, match="staged text layout"):
            report_template.run("new", None, name="Refused", staged=identity)
    assert all(item["name"] != "Refused" for item in catalog_records.report_templates(catalog_root))
    example.run(identity, "render", None, None, None)
    example.run(identity, "review", None, None, None)
    assert example_state.state(catalog_root, identity)["reviewed"]


def test_overlay_failure_invalidates_saved_layout_and_recovers_through_render(catalog_root, tmp_path, monkeypatch):
    identity, stage, _ = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "review", None, None, None)
    before = (stage / OVERLAY).read_bytes()
    publish = example_staging.publish_png

    def fail_overlay(image, path, kind):
        if kind == "text layout image":
            assert "text_layout" not in example_staging.manifest(stage)
            assert example_staging.REVIEWED not in example_staging.manifest(stage)
            raise ProjectError("simulated text layout image failure")
        return publish(image, path, kind)

    with monkeypatch.context() as failing:
        failing.setattr(example_staging, "publish_png", fail_overlay)
        with pytest.raises(ProjectError, match="simulated text layout"):
            example.run(identity, "render", None, None, None)
    assert (stage / OVERLAY).read_bytes() == before
    state = example_state.state(catalog_root, identity)
    assert state["reviewed"] is None and state["text_layout"] is None and state["generation_incomplete"]
    with pytest.raises(ProjectError, match="generation is incomplete"):
        example.run(identity, "review", None, None, None)
    example.run(identity, "render", None, None, None)
    example.run(identity, "review", None, None, None)
    assert example_state.state(catalog_root, identity)["reviewed"]


@pytest.mark.parametrize("step,box", [("canvas", "0,0,400,240"), ("background", None)])
def test_a_canvas_reset_removes_staged_text_geometry_and_a_background_rerun_resolves_it_again(catalog_root, tmp_path, monkeypatch, step, box):
    identity, stage, _ = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "review", None, None, None)
    example.run(identity, step, None, box, None)
    kept = step == "background"
    assert ("text_layout" in example_staging.manifest(stage)) is kept and (stage / OVERLAY).exists() is kept
    assert example_state.state(catalog_root, identity)["reviewed"] is None


def test_absent_named_text_requires_no_overlay(catalog_root, tmp_path, monkeypatch):
    identity, stage, _ = _staged(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "layers", None, None, "header", names='{"title": null, "subtitle": null}')
    assert example_staging.manifest(stage)["text_layout"]["rooms"] == {}
    assert example_staging.manifest(stage)["text_layout"]["file"] is None and not (stage / OVERLAY).exists()
    artwork = [
        {"box": box, "surface": {"background": None, "border": None, "radius": 0}, "items": [{"id": name, "kind": "image", "box": box, "logo": False}]}
        for box, name in ((TITLE, "upper"), (SUBTITLE, "lower"))
    ]
    example.run(identity, "layers", None, None, "header", design=json.dumps(artwork))
    example.run(identity, "review", None, None, None)
    monkeypatch.setattr(slots, "room", _cannot_resolve)
    assert "title" not in example_arrangement.arrangement(catalog_root, identity)["regions"]
