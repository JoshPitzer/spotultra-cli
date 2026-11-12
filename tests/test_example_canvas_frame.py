import hashlib

import pytest
from PIL import Image, ImageDraw

from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import warning as example_warning
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.design import constants
from spotultra.core.design.framing import boxes as framing_boxes
from spotultra.core.design.framing import canvas as framing_canvas
from spotultra.core.design.framing import cleanup as framing_cleanup
from spotultra.core.design.framing import loading as framing_loading
from spotultra.core.design.framing import rounding as framing_rounding
from spotultra.core.design.margins import background as margins_background


def _framed(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 8, 623, 407), radius=14, fill=(135, 200, 230), outline=(25, 30, 40), width=3)
    draw.rectangle((27, 18, 29, 20), fill=(25, 30, 40))
    shared = tmp_path / "framed.png"
    image.save(shared)
    identity = example.run(None, None, str(shared), None, None)["example"]
    stage = catalog_examples.example_stage(catalog_root, identity)
    raw = catalog_examples.example_raw(catalog_root, catalog_examples.examples(catalog_root)[0])
    return identity, stage, raw


def test_automatic_canvas_removes_frame_corners_and_keeps_source_coordinates(catalog_root, tmp_path, monkeypatch):
    identity, stage, raw = _framed(catalog_root, tmp_path, monkeypatch)
    before = hashlib.sha256(raw.read_bytes()).hexdigest()
    result = example.run(identity, "canvas", None, None, None)
    record = example_staging.manifest(stage)["targets"]["canvas-content"]
    cleanup = record["frame_cleanup"]
    assert cleanup["explicit_frame"] and cleanup["removed_pixels"] > 0 and cleanup["uncertain"] == []
    assert result["frame_cleanup"] == cleanup
    with Image.open(stage / constants.CANVAS_FILE) as image:
        assert image.mode == "RGB" and image.size == (record["box"][2] - record["box"][0], record["box"][3] - record["box"][1])
        assert image.getpixel((27 - record["box"][0], 18 - record["box"][1])) == (25, 30, 40)
    assert hashlib.sha256(raw.read_bytes()).hexdigest() == before
    for module in (framing_rounding, margins_background):
        monkeypatch.setattr(module, "corners", lambda *a: pytest.fail("stored corner geometry must survive matte cleanup"))
    background = example.run(identity, "background", None, None, None)
    assert background["corners"] == cleanup["corners"]


def test_explicit_canvas_box_keeps_exact_source_pixels(catalog_root, tmp_path, monkeypatch):
    identity, stage, raw = _framed(catalog_root, tmp_path, monkeypatch)
    image = framing_loading.load(raw)
    box = framing_canvas.canvas_box(image)
    expected = framing_boxes.crop(image, box)
    example.run(identity, "canvas", None, None, None)
    assert "frame_cleanup" in example_staging.manifest(stage)["targets"]["canvas-content"]
    monkeypatch.setattr(framing_cleanup, "clean_frame_corners", lambda *a: pytest.fail("explicit source crop must remain exact"))
    example.run(identity, "canvas", None, ",".join(map(str, box)), None)
    assert "frame_cleanup" not in example_staging.manifest(stage)["targets"]["canvas-content"]
    with Image.open(stage / constants.CANVAS_FILE) as actual:
        assert actual.mode == "RGB" and actual.tobytes() == expected.tobytes()


def test_frame_uncertainty_is_not_resolved_by_unrelated_layer_coverage():
    record = {
        "targets": {
            "canvas-content": {
                "status": "captured",
                "box": [10, 20, 210, 140],
                "frame_cleanup": {"corners": {"top_left": 14}, "uncertain": [{"corner": "top_left", "reason": "frame_connected_content"}]},
            },
            "canvas-header": {"status": "captured", "chosen": True, "regions": [[0, 0, 200, 120]]},
        }
    }
    projected = example_warning.projection(record)
    assert len(projected["warnings"]) == 1
    assert projected["resolved_warnings"] == []
    assert projected["warning_details"][0]["code"] == "ambiguous-frame-corner"
    assert projected["warning_details"][0]["regions"] == [[0, 0, 60, 60]]
