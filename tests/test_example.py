import hashlib
import json
import uuid
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from spotultra import cli
from spotultra.commands import example
from spotultra.core import catalog, design
from spotultra.errors import ProjectError

FRAME = (236, 236, 236)
CANVAS = (245, 242, 248)
BAND = (221, 218, 226)
INK = (30, 30, 40)
WHITE = (255, 255, 255)


@pytest.fixture
def at_catalog(catalog_root, monkeypatch) -> Path:
    monkeypatch.chdir(catalog_root)
    return catalog_root


def _example_image(path: Path) -> Path:
    im = Image.new("RGB", (1020, 620), FRAME)
    draw = ImageDraw.Draw(im)
    draw.rectangle((10, 10, 1009, 609), fill=CANVAS)
    draw.rectangle((10, 70, 1009, 210), fill=BAND)
    draw.rectangle((30, 25, 60, 55), fill=(31, 111, 235))
    draw.rectangle((70, 32, 230, 48), fill=INK)
    for x in (700, 790, 880):
        draw.rectangle((x, 30, x + 70, 50), fill=INK)
    draw.rectangle((30, 85, 989, 160), fill=WHITE)
    draw.rectangle((50, 100, 200, 112), fill=(31, 111, 235))
    for x in (30, 350, 670):
        draw.rectangle((x, 225, x + 120, 234), fill=INK)
        draw.rectangle((x, 242, x + 300, 268), fill=WHITE)
        draw.rectangle((x + 10, 250, x + 40, 260), fill=INK)
    for top in (300, 460):
        for left in (30, 520):
            draw.rectangle((left, top, left + 470, top + 140), fill=WHITE)
            draw.rectangle((left + 20, top + 15, left + 200, top + 27), fill=INK)
            draw.rectangle((left + 40, top + 60, left + 400, top + 120), fill=(60, 140, 240))
    im.save(path, "PNG")
    return path


def test_the_steps_text_and_storage_come_from_data(at_catalog, tmp_path, monkeypatch):
    steps = example.run(None, None, None, None, None, steps=True)
    assert "canvas" in steps and "background" in steps and "layers" in steps and "spotultra example --file <image>" in steps
    assert list(example.targets()) == ["canvas-content", "canvas-background", "canvas-header", "canvas-navigation", "canvas-slicers", "canvas-chart-area"]
    assert example.run(None, None, None, None, None)["next"].startswith("no example images yet")
    monkeypatch.setattr(catalog, "_now", lambda: "2030-01-02T03:04:05Z")
    image = _example_image(tmp_path / "shared.png")
    stored = example.run(None, None, str(image), None, None)
    entry = catalog.examples(at_catalog)[0]
    assert uuid.UUID(entry["example"]) and entry["extension"] == ".png" and entry["sha256"] == hashlib.sha256(image.read_bytes()).hexdigest()
    assert stored["example"] == entry["example"] and stored["captured"] == [] and "canvas`" in stored["next"] and entry["example"] in stored["next"]
    assert stored["pending"] == list(example.targets()) and stored["targets"]["canvas-content"] == "pending"
    home = at_catalog / catalog.SETTINGS_DIR / catalog.EXAMPLES_DIR
    assert home == catalog.examples_home(at_catalog) and (home / catalog.EXAMPLES_RAW_DIR / f"{entry['example']}.png").read_bytes() == image.read_bytes()
    assert json.loads((home / catalog.EXAMPLES_MANIFEST).read_text()) == {"images": [entry]}
    with pytest.raises(ProjectError, match=rf"the catalog already holds this image as example {entry['example']}"):
        example.run(None, None, str(image), None, None)
    (tmp_path / "notes.txt").write_text("x")
    with pytest.raises(ProjectError, match=r"notes\.txt: an example is an image"):
        example.run(None, None, str(tmp_path / "notes.txt"), None, None)
    with pytest.raises(ProjectError, match="no example 'nope' in the catalog"):
        example.run("nope", None, None, None, None)
    listed = example.run(None, None, None, None, None)
    assert [e["example"] for e in listed["examples"]] == [entry["example"]]
    assert not (catalog.report_template_dir(at_catalog) / "_processing").exists() and catalog.read_assets(catalog.report_template_dir(at_catalog)) == {}


def test_the_steps_stage_the_canvas_the_background_and_the_layers(at_catalog, tmp_path):
    stored = example.run(None, None, str(_example_image(tmp_path / "shared.png")), None, None)
    example_id = stored["example"]
    stage = catalog.example_stage(at_catalog, example_id)
    assert stage == at_catalog / catalog.SETTINGS_DIR / catalog.EXAMPLES_DIR / catalog.EXAMPLES_STAGE_DIR / example_id
    with pytest.raises(ProjectError, match=r"canvas-content\.png is missing: run the `canvas` step first"):
        example.run(example_id, "background", None, None, None)
    canvas = example.run(example_id[:8], "canvas", None, None, None)
    box = canvas["box"]
    assert canvas["wrote"] == "canvas-content.png" and 4 <= box[0] <= 14 and 4 <= box[1] <= 14 and 1006 <= box[2] <= 1016 and 606 <= box[3] <= 616
    assert canvas["captured"] == ["canvas-content"] and "canvas-background" in canvas["pending"] and "background`" in canvas["next"]
    with pytest.raises(ProjectError, match=r"canvas-background\.png is missing: run the `background` step first"):
        example.run(example_id, "layers", None, None, None)
    back = example.run(example_id, "background", None, None, None)
    assert back["wrote"] == "canvas-background.png" and back["kind"] == "image" and back["colour"] == design.hex_colour(CANVAS)
    assert len(back["bands"]) == 1 and back["bands"][0]["colour"] == design.hex_colour(BAND) and 0.08 < back["bands"][0]["from"] < 0.12
    assert not back["varies_across"] and "layers`" in back["next"]
    image = design.load(stage / design.BACKGROUND_FILE)
    assert image.size == (box[2] - box[0], box[3] - box[1]) and image.getpixel((500, 400)) == CANVAS and image.getpixel((500, 120)) == BAND
    layers = example.run(example_id, "layers", None, None, None)
    boxes = layers["boxes"]
    assert set(layers["wrote"]) == {f"canvas-{n}.png" for n in design.LAYERS} and set(boxes) == {f"canvas-{n}" for n in design.LAYERS}
    assert boxes["canvas-header"][0] == 0 and boxes["canvas-header"][2] < 400 and boxes["canvas-header"][3] < 80
    assert boxes["canvas-navigation"][0] > 600 and boxes["canvas-navigation"][2] == image.size[0] and boxes["canvas-navigation"][1] == boxes["canvas-header"][1]
    assert 200 <= boxes["canvas-slicers"][1] <= 215 and 255 <= boxes["canvas-slicers"][3] <= 275
    assert 280 <= boxes["canvas-chart-area"][1] <= 292 and 590 <= boxes["canvas-chart-area"][3] <= image.size[1]
    header = design.load(stage / "canvas-header.png")
    assert header.size == image.size and header.getpixel((500, 400)) == CANVAS and header.getpixel((35, 30)) == (31, 111, 235)
    charts = design.load(stage / "canvas-chart-area.png")
    assert charts.getpixel((35, 30)) == CANVAS and charts.getpixel((60, 330)) == WHITE and charts.getpixel((60, 250)) == CANVAS
    assert layers["captured"] == list(example.targets()) and layers["pending"] == [] and layers["next"].startswith(f"example {example_id} is staged")
    record = json.loads((stage / example.STAGE_FILE).read_text())["targets"]
    assert set(record) == set(example.targets()) and all(t["status"] == "captured" and t["at"].endswith("Z") for t in record.values())
    assert record["canvas-content"]["box"] == box and record["canvas-content"]["raw_size"] == [1020, 620] and record["canvas-content"]["chosen"] is False
    assert record["canvas-background"]["kind"] == "image" and record["canvas-background"]["file"] == "canvas-background.png"
    assert record["canvas-header"]["box"] == boxes["canvas-header"] and record["canvas-header"]["file"] == "canvas-header.png"
    one = example.run(example_id, "layers", None, "0,200,600,280", "slicers")
    assert one["wrote"] == ["canvas-slicers.png"] and one["boxes"] == {"canvas-slicers": [0, 200, 600, 280]}
    record = json.loads((stage / example.STAGE_FILE).read_text())["targets"]
    assert record["canvas-slicers"]["chosen"] is True and record["canvas-header"]["box"] == boxes["canvas-header"]
    assert design.load(stage / "canvas-slicers.png").getpixel((700, 250)) == CANVAS
    with pytest.raises(ProjectError, match=r"rerun one layer with `--layer <header\|navigation\|slicers\|chart-area> --box"):
        example.run(example_id, "layers", None, "0,0,10,10", None)
    gone = example.run(example_id, "layers", None, "none", "navigation")
    assert gone["wrote"] == [] and gone["boxes"] == {"canvas-navigation": None} and not (stage / "canvas-navigation.png").exists()
    assert gone["absent"] == ["canvas-navigation"] and gone["pending"] == [] and gone["next"].startswith(f"example {example_id} is staged")
    assert json.loads((stage / example.STAGE_FILE).read_text())["targets"]["canvas-navigation"] == {
        "status": "absent",
        "chosen": True,
        "at": gone["targets"] and json.loads((stage / example.STAGE_FILE).read_text())["targets"]["canvas-navigation"]["at"],
    }
    with pytest.raises(ProjectError, match=r"--box '1,2,3': four whole numbers"):
        example.run(example_id, "canvas", None, "1,2,3", None)
    with pytest.raises(ProjectError, match="must lie within the image"):
        example.run(example_id, "canvas", None, "0,0,5000,10", None)
    again = example.run(example_id, "canvas", None, "10,10,1010,610", None)
    assert again["box"] == [10, 10, 1010, 610] and again["captured"] == ["canvas-content"] and len(again["pending"]) == len(example.targets()) - 1
    assert not (stage / "canvas-background.png").exists() and not (stage / "canvas-header.png").exists()
    record = json.loads((stage / example.STAGE_FILE).read_text())["targets"]
    assert (
        record["canvas-content"]["chosen"] is True
        and record["canvas-background"] == {"status": "pending"}
        and record["canvas-slicers"] == {"status": "pending"}
    )


def test_a_flat_canvas_is_one_colour(tmp_path):
    im = Image.new("RGB", (400, 200), CANVAS)
    draw = ImageDraw.Draw(im)
    draw.rectangle((40, 40, 360, 160), fill=WHITE)
    draw.rectangle((60, 60, 200, 70), fill=INK)
    image, finding = design.background(im)
    assert finding == {"kind": "colour", "colour": design.hex_colour(CANVAS), "bands": [], "varies_across": False}
    assert image.getpixel((200, 100)) == CANVAS
    boxes = design.layer_boxes(im, image)
    assert boxes["header"] == (0, 40, 400, 90) and boxes["navigation"] is None and boxes["slicers"] is None and boxes["chart-area"] is None


def test_cli_parses_example():
    args = cli.parser().parse_args(["example", "abc", "layers", "--layer", "slicers", "--box", "0,1,2,3"])
    assert (args.example, args.action, args.layer, args.box, args.file, args.steps) == ("abc", "layers", "slicers", "0,1,2,3", None, False)
    assert cli.parser().parse_args(["example", "--steps"]).steps is True and cli.parser().parse_args(["example"]).example is None
    assert cli.parser().parse_args(["example", "--file", "x.png"]).file == "x.png"
