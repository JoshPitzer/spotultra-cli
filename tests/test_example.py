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
TINTED = (248, 249, 253)
FAINT = (253, 253, 253)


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
    draw.rectangle((50, 95, 120, 101), fill=INK)
    draw.rectangle((50, 110, 200, 140), fill=INK)
    for x in (30, 350, 670):
        draw.rectangle((x, 226, x + 120, 231), fill=INK)
        draw.rectangle((x, 242, x + 300, 268), fill=WHITE)
        draw.rectangle((x + 10, 252, x + 40, 257), fill=INK)
    for top in (300, 460):
        for left in (30, 520):
            draw.rectangle((left, top, left + 470, top + 140), fill=WHITE)
            draw.rectangle((left + 20, top + 15, left + 200, top + 27), fill=INK)
            draw.rectangle((left + 40, top + 60, left + 400, top + 120), fill=(60, 140, 240))
    for left in (760, 820, 880):
        draw.rectangle((left, 310, left + 50, 332), outline=INK, width=2)
    im.save(path, "PNG")
    return path


def test_the_steps_text_and_storage_come_from_data(at_catalog, tmp_path, monkeypatch):
    steps = example.run(None, None, None, None, None, steps=True)
    assert "canvas" in steps and "background" in steps and "layers" in steps and "spotultra example --file <image>" in steps
    assert "a prefix of the id" in steps and "refine last" in steps and "nothing to drop or keep" in steps and "section heading" in steps
    assert list(example.targets()) == [
        "canvas-content",
        "canvas-background",
        "canvas-header",
        "canvas-navigation",
        "canvas-figures",
        "canvas-slicers",
        "canvas-chart-area",
        "canvas-controls",
    ]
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
    regions, panels = layers["regions"], layers["panels"]
    assert set(layers["wrote"]) == {f"canvas-{n}.png" for n in design.LAYERS} and [p["id"] for p in panels] == [f"p{i + 1}" for i in range(len(panels))]
    header, navigation = regions["canvas-header"][0], regions["canvas-navigation"][0]
    assert header[0] == 0 and header[2] < 400 and header[3] < 80 and len(regions["canvas-header"]) == 1
    assert navigation[0] > 600 and navigation[2] == image.size[0] and navigation[1] == header[1]
    figures, slicers, charts = regions["canvas-figures"], regions["canvas-slicers"], regions["canvas-chart-area"]
    assert len(figures) == 1 and 70 <= figures[0][1] <= 80 and 148 <= figures[0][3] <= 156 and figures[0][0] <= 22 and figures[0][2] >= 978
    assert len(slicers) == 3 and all(212 <= r[1] <= 220 and 255 <= r[3] <= 262 for r in slicers) and [r[0] for r in slicers] == sorted(r[0] for r in slicers)
    assert len(charts) == 4 and all(r[1] <= 292 or r[1] >= 440 for r in charts) and charts[0][2] < charts[1][0] and max(r[3] for r in charts) >= 585
    controls = regions["canvas-controls"]
    assert (
        len(controls) == 1 and 740 <= controls[0][0] <= 760 and 296 <= controls[0][1] <= 308 and 900 <= controls[0][2] <= 940 and 318 <= controls[0][3] <= 336
    )
    assert {tuple(r) for name in ("canvas-figures", "canvas-slicers", "canvas-chart-area") for r in regions[name]} == {tuple(p["box"]) for p in panels}
    assert all(p["found"] == "colour" for p in panels)
    control_image = design.load(stage / "canvas-controls.png")
    assert control_image.getpixel((799, 311)) == INK and control_image.getpixel((60, 330)) == CANVAS
    header_image = design.load(stage / "canvas-header.png")
    assert header_image.size == image.size and header_image.getpixel((500, 400)) == CANVAS and header_image.getpixel((35, 30)) == (31, 111, 235)
    chart_image = design.load(stage / "canvas-chart-area.png")
    assert chart_image.getpixel((35, 30)) == CANVAS and chart_image.getpixel((60, 330)) == WHITE and chart_image.getpixel((60, 250)) == CANVAS
    figure_image = design.load(stage / "canvas-figures.png")
    assert figure_image.getpixel((500, 120)) == WHITE and figure_image.getpixel((60, 330)) == CANVAS
    assert layers["captured"] == list(example.targets()) and layers["pending"] == [] and layers["warnings"] == [] and layers["excludes"] == {}
    assert layers["reviewed"] is None and layers["next"].startswith(f"example {example_id} has every target captured or absent")
    reviewed = example.run(example_id, "review", None, None, None)
    assert reviewed["reviewed"].endswith("Z") and reviewed["next"].startswith(f"example {example_id} is staged")
    record = json.loads((stage / example.STAGE_FILE).read_text())
    assert [p["id"] for p in record["panels"]] == [p["id"] for p in panels]
    target = record["targets"]
    assert set(target) == set(example.targets()) and all(t["status"] == "captured" and t["at"].endswith("Z") for t in target.values())
    assert target["canvas-content"]["box"] == box and target["canvas-content"]["raw_size"] == [1020, 620] and target["canvas-content"]["chosen"] is False
    assert target["canvas-background"]["kind"] == "image" and target["canvas-background"]["file"] == "canvas-background.png"
    assert target["canvas-slicers"]["regions"] == [list(r) for r in slicers] and target["canvas-slicers"]["file"] == "canvas-slicers.png"
    first = next(p["id"] for p in panels if tuple(p["box"]) == tuple(slicers[0]))
    dropped = example.run(example_id, "layers", None, None, "slicers", drop=first)
    assert (
        dropped["wrote"] == ["canvas-slicers.png"]
        and len(dropped["regions"]["canvas-slicers"]) == 2
        and design.load(stage / "canvas-slicers.png").getpixel((40, 255)) == CANVAS
    )
    kept = example.run(example_id, "layers", None, None, "figures", keep=first)
    assert set(kept["wrote"]) == {"canvas-figures.png"} and tuple(slicers[0]) in {tuple(r) for r in kept["regions"]["canvas-figures"]}
    assert design.load(stage / "canvas-figures.png").getpixel((40, 255)) == WHITE
    moved = example.run(example_id, "layers", None, None, "slicers", keep=first)
    assert (
        set(moved["wrote"]) == {"canvas-slicers.png", "canvas-figures.png"}
        and len(moved["regions"]["canvas-slicers"]) == 3
        and len(moved["regions"]["canvas-figures"]) == 1
    )
    excluded = example.run(example_id, "layers", None, None, "slicers", exclude="0,200,600,280")
    assert excluded["wrote"] == ["canvas-slicers.png"] and design.load(stage / "canvas-slicers.png").getpixel((40, 255)) == CANVAS
    assert excluded["excludes"] == {"canvas-slicers": [[0, 200, 600, 280]]} and excluded["reviewed"] is None
    assert design.load(stage / "canvas-slicers.png").getpixel((700, 255)) == WHITE
    record = json.loads((stage / example.STAGE_FILE).read_text())["targets"]["canvas-slicers"]
    assert record["excludes"] == [[0, 200, 600, 280]] and record["chosen"] is True and len(record["regions"]) == 3
    with pytest.raises(ProjectError, match=r"no panel 'p99' in this example's stage; the panels are p1"):
        example.run(example_id, "layers", None, None, "slicers", drop="p99")
    with pytest.raises(ProjectError, match=r"panel p1 is not in canvas-navigation|is not in canvas-navigation"):
        example.run(example_id, "layers", None, None, "navigation", drop="p1")
    with pytest.raises(ProjectError, match=r"refine one layer: `--layer <header\|navigation\|figures\|slicers\|chart-area\|controls>` with one of"):
        example.run(example_id, "layers", None, "0,0,10,10", None)
    added = example.run(example_id, "layers", None, None, "slicers", add="700,300,900,340")
    assert added["wrote"] == ["canvas-slicers.png"] and len(added["regions"]["canvas-slicers"]) == 4
    assert added["regions"]["canvas-slicers"][-1] == [700, 300, 900, 340]
    assert added["excludes"] == {"canvas-slicers": [[0, 200, 600, 280]]} and design.load(stage / "canvas-slicers.png").getpixel((720, 335)) == WHITE
    assert len(example.run(example_id, "layers", None, None, "slicers", add="700,300,900,340")["regions"]["canvas-slicers"]) == 4
    with pytest.raises(ProjectError, match="refine one layer"):
        example.run(example_id, "layers", None, None, "slicers", add="700,300,900,340", exclude="1,2,3,4")
    with pytest.raises(ProjectError, match="refine one layer"):
        example.run(example_id, "layers", None, "0,0,10,10", "slicers", drop="p1")
    gone = example.run(example_id, "layers", None, "none", "canvas-navigation")
    assert gone["wrote"] == [] and gone["regions"]["canvas-navigation"] == "absent" and not (stage / "canvas-navigation.png").exists()
    assert gone["absent"] == ["canvas-navigation"] and gone["pending"] == [] and gone["next"].startswith(f"example {example_id} has every target")
    whole = example.run(example_id, "layers", None, "0,200,1000,280", "slicers")
    assert (
        whole["regions"]["canvas-slicers"] == [[0, 200, 1000, 280]]
        and json.loads((stage / example.STAGE_FILE).read_text())["targets"]["canvas-slicers"]["excludes"] == []
    )
    with pytest.raises(ProjectError, match=r"--box '1,2,3': four whole numbers"):
        example.run(example_id, "canvas", None, "1,2,3", None)
    with pytest.raises(ProjectError, match="must lie within the image"):
        example.run(example_id, "canvas", None, "0,0,5000,10", None)
    again = example.run(example_id, "canvas", None, "10,10,1010,610", None)
    with pytest.raises(ProjectError, match="review comes last: canvas-background"):
        example.run(example_id, "review", None, None, None)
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
    square = dict.fromkeys(("top_left", "top_right", "bottom_left", "bottom_right"), 0)
    assert finding == {"kind": "colour", "colour": design.hex_colour(CANVAS), "bands": [], "varies_across": False, "corners": square}
    assert image.getpixel((200, 100)) == CANVAS
    layers, panels, warnings = design.assign(im, image)
    assert layers["chart-area"] == [(40, 40, 361, 161)] and panels == [{"box": (40, 40, 361, 161), "found": "colour"}] and warnings == []
    assert all(not layers[name] for name in design.LAYERS if name != "chart-area")
    assert design.controls(im, []) == []


def test_tinted_panels_on_a_white_canvas_are_found():
    im = Image.new("RGB", (1000, 600), WHITE)
    draw = ImageDraw.Draw(im)
    draw.rectangle((30, 20, 300, 50), fill=INK)
    for left in (700, 790, 880):
        draw.rectangle((left, 25, left + 70, 45), fill=INK)
    for left in (400, 560, 720):
        draw.rectangle((left, 54, left + 40, 58), fill=(110, 110, 120))
        draw.rectangle((left, 62, left + 120, 82), fill=(235, 235, 240))
    for left in (30, 350, 670):
        draw.rectangle((left, 110, left + 300, 300), fill=TINTED)
        draw.rectangle((left + 20, 125, left + 120, 132), fill=(110, 110, 120))
        draw.rectangle((left + 20, 140, left + 160, 175), fill=INK)
        draw.rectangle((left + 20, 185, left + 60, 191), fill=INK)
        draw.rectangle((left + 70, 185, left + 100, 191), fill=INK)
        draw.polygon([(left + 20, 290), (left + 100, 220), (left + 180, 270), (left + 280, 210), (left + 280, 290)], fill=(211, 222, 255))
    for left in (30, 520):
        draw.rectangle((left, 320, left + 450, 580), fill=FAINT)
        draw.rectangle((left + 20, 335, left + 200, 347), fill=INK)
        for bar in range(4):
            draw.rectangle((left + 40 + bar * 100, 380 + bar * 25, left + 100 + bar * 100, 530), fill=(86, 59, 143))
            draw.rectangle((left + 45 + bar * 100, 545, left + 95 + bar * 100, 552), fill=INK)
    back, finding = design.background(im)
    assert finding["kind"] == "colour" and finding["colour"] == design.hex_colour(WHITE)
    layers, panels, warnings = design.assign(im, back)
    assert warnings == [] and len(panels) == 5, panels
    assert [p["found"] for p in panels] == ["colour", "colour", "colour", "tint", "tint"]
    header, navigation, slicers = layers["header"], layers["navigation"], layers["slicers"]
    assert len(header) == 1 and header[0][0] == 0 and 300 < header[0][2] < 400 and header[0][3] <= 54
    assert len(navigation) == 1 and 640 <= navigation[0][0] <= 700 and navigation[0][2] == 1000 and navigation[0][3] <= 54
    assert len(slicers) == 1 and 396 <= slicers[0][0] <= 400 and 840 <= slicers[0][2] <= 844 and 50 <= slicers[0][1] <= 54 and 82 <= slicers[0][3] <= 84
    assert [r[1] for r in layers["figures"]] == [110, 110, 110] and all(r[3] == 301 for r in layers["figures"])
    assert [r[:2] for r in layers["chart-area"]] == [(30, 320), (520, 320)] and all(r[3] == 581 for r in layers["chart-area"])


def test_a_white_card_in_a_coloured_frame_is_the_canvas(tmp_path):
    im = Image.new("RGB", (1200, 700), WHITE)
    draw = ImageDraw.Draw(im)
    draw.rounded_rectangle((20, 20, 1179, 679), radius=24, fill=(181, 180, 226))
    draw.rounded_rectangle((40, 40, 1159, 659), radius=16, fill=WHITE)
    draw.rectangle((60, 55, 320, 85), fill=INK)
    for left in (60, 340, 620, 900):
        draw.rectangle((left, 120, left + 200, 240), fill=TINTED)
        draw.rectangle((left + 20, 140, left + 180, 175), fill=INK)
    for left in (60, 620):
        draw.rectangle((left, 330, left + 400, 560), fill=TINTED)
        draw.rectangle((left + 40, 380, left + 360, 520), fill=(86, 59, 143))
    assert design.canvas_colour(im, (0, 0, 1200, 700)) == WHITE
    assert design.canvas_box(im) == (40, 40, 1160, 660)
    canvas = im.crop(design.canvas_box(im))
    radius = design.corners(canvas)
    assert all(12 <= r <= 20 for r in radius.values()), radius
    back, finding = design.background(canvas)
    assert finding["kind"] == "colour" and finding["colour"] == design.hex_colour(WHITE) and finding["bands"] == []
    assert back.getpixel((3, 3)) == WHITE and back.getpixel((1116, 616)) == WHITE
    surround = Image.new("RGB", (1200, 700), WHITE)
    draw = ImageDraw.Draw(surround)
    draw.rectangle((0, 0, 1199, 39), fill=(40, 40, 48))
    draw.rectangle((30, 60, 1169, 679), fill=CANVAS)
    for left in (60, 340, 620, 900):
        draw.rectangle((left, 80, left + 240, 300), fill=WHITE)
    for left in (60, 620):
        draw.rectangle((left, 330, left + 520, 660), fill=WHITE)
    assert design.canvas_colour(surround, (0, 0, 1200, 700)) == WHITE and design.tone(surround, (0, 0, 1200, 700)) == CANVAS
    assert design.canvas_box(surround) == (30, 60, 1170, 680)
    cream = Image.new("RGB", (1200, 700), (255, 235, 205))
    draw = ImageDraw.Draw(cream)
    draw.rounded_rectangle((4, 4, 1195, 695), radius=20, fill=(248, 197, 166))
    draw.rounded_rectangle((20, 24, 1179, 675), radius=12, fill=(255, 249, 238))
    draw.rectangle((20, 24, 1179, 100), fill=(254, 241, 227))
    draw.rectangle((60, 40, 500, 80), fill=INK)
    for left in (40, 340, 640, 940):
        draw.rectangle((left, 120, left + 200, 240), fill=WHITE)
        draw.rectangle((left + 20, 140, left + 180, 175), fill=INK)
    for left in (40, 620):
        draw.rectangle((left, 280, left + 500, 640), fill=WHITE)
        draw.rectangle((left + 40, 460, left + 460, 600), fill=(100, 120, 140))
    for left in (900, 1040):
        draw.rectangle((left, 44, left + 110, 70), fill=(107, 123, 140))
        draw.rectangle((left, 32, left + 40, 38), fill=(110, 110, 120))
    assert design.canvas_choice(cream) == ((20, 24, 1180, 676), (255, 249, 238))
    canvas = cream.crop(design.canvas_box(cream))
    back, finding = design.background(canvas)
    layers, _, _ = design.assign(canvas, back, finding)
    assert len(layers["header"]) == 1 and layers["header"][0][2] <= 880 and layers["navigation"] == []
    assert len(layers["slicers"]) == 1 and 860 <= layers["slicers"][0][0] <= 880 and layers["slicers"][0][2] >= 1130 and layers["slicers"][0][3] <= 76
    banded = Image.new("RGB", (1200, 700), WHITE)
    draw = ImageDraw.Draw(banded)
    draw.rectangle((0, 0, 1199, 139), fill=(18, 22, 61))
    draw.rectangle((40, 40, 400, 90), fill=WHITE)
    for left in (40, 620):
        draw.rectangle((left, 200, left + 500, 640), fill=(245, 245, 250))
        draw.rectangle((left + 40, 400, left + 460, 600), fill=(100, 120, 140))
    assert design.framed_box(banded, WHITE) is None


def test_a_white_page_leaves_its_layers_pending_with_a_warning(at_catalog, tmp_path):
    im = Image.new("RGB", (1000, 600), (255, 255, 255))
    draw = ImageDraw.Draw(im)
    draw.rectangle((0, 0, 999, 120), fill=(18, 22, 61))
    draw.rectangle((30, 30, 300, 60), fill=WHITE)
    for top in (160, 400):
        for left in (30, 520):
            draw.rectangle((left + 20, top + 15, left + 200, top + 27), fill=INK)
            draw.rectangle((left + 40, top + 60, left + 400, top + 120), fill=(60, 140, 240))
    path = tmp_path / "white.png"
    im.save(path, "PNG")
    stored = example.run(None, None, str(path), None, None)
    example_id = stored["example"]
    stage = catalog.example_stage(at_catalog, example_id)
    canvas = example.run(example_id, "canvas", None, None, None)
    assert canvas["box"][2] - canvas["box"][0] >= 800 and canvas["box"][3] - canvas["box"][1] >= 480
    example.run(example_id, "background", None, None, None)
    layers = example.run(example_id, "layers", None, None, None)
    assert layers["warnings"] == [] and "canvas-header" in layers["captured"] and layers["regions"]["canvas-header"][0][1] < 60
    assert "canvas-chart-area" in layers["pending"] and "canvas-figures" in layers["pending"] and layers["absent"] == []
    assert layers["next"].startswith(f"example {example_id} has run its layers step and these targets are still pending")
    (stage / example.STAGE_FILE).write_text(json.dumps({**json.loads((stage / example.STAGE_FILE).read_text()), "panels": []}))
    unfound = example.run(example_id, None, None, None, None)["next"]
    assert unfound.startswith(f"example {example_id} has run its layers step and found no panel it could tell from the canvas")
    assert "nothing to drop or keep" in unfound and "--box none" in unfound
    with pytest.raises(ProjectError, match="review comes last"):
        example.run(example_id, "review", None, None, None)


def test_measure_reports_the_frame_the_canvas_the_panels_and_a_region(at_catalog, tmp_path):
    stored = example.run(None, None, str(_example_image(tmp_path / "shared.png")), None, None)
    example_id = stored["example"]
    stage = catalog.example_stage(at_catalog, example_id)
    raw = example.run(example_id, "measure", None, None, None)
    assert raw["image"] == "raw" and raw["size"] == [1020, 620] and raw["canvas_colour"] == design.hex_colour(CANVAS)
    assert raw["frame"]["left"] == {"runs": [{"from": 0, "to": 10, "colour": design.hex_colour(FRAME)}], "canvas_at": 10}
    assert raw["frame"]["top"]["canvas_at"] == 10 and raw["frame"]["bottom"]["canvas_at"] == 10 and 4 <= raw["canvas_box"][0] <= 14
    along = example.run(example_id, "measure", None, None, None, row=300, raw_image=True)["line"]
    assert along["row"] == 300 and along["from"] == 0 and along["to"] == 1020
    frame, canvas, white = (design.hex_colour(c) for c in (FRAME, CANVAS, WHITE))
    assert along["runs"][:2] == [{"from": 0, "to": 10, "colour": frame}, {"from": 10, "to": 30, "colour": canvas}]
    assert {"from": 30, "to": 501, "colour": white} in along["runs"] and along["runs"][-1] == {"from": 1010, "to": 1020, "colour": frame}
    down = example.run(example_id, "measure", None, "0,0,100,100", None, column=15, raw_image=True)["line"]
    band = design.hex_colour(BAND)
    expected = [{"from": 0, "to": 10, "colour": frame}, {"from": 10, "to": 70, "colour": canvas}, {"from": 70, "to": 100, "colour": band}]
    assert down == {"column": 15, "from": 0, "to": 100, "runs": expected}
    with pytest.raises(ProjectError, match="--row 700: outside the image's rows 0 to 619"):
        example.run(example_id, "measure", None, None, None, row=700, raw_image=True)
    with pytest.raises(ProjectError, match="--column 5: outside the image's columns 0 to 1019 within --box"):
        example.run(example_id, "measure", None, "10,10,100,100", None, column=5, raw_image=True)
    with pytest.raises(ProjectError, match="--row or --column, not both"):
        example.run(example_id, "measure", None, None, None, row=1, column=1)
    region = example.run(example_id, "measure", None, "30,85,990,161", None)
    assert region["region"]["width"] == 960 and region["region"]["colours"][0]["colour"] == design.hex_colour(WHITE) and region["region"]["text_height"] >= 30
    assert "content_share" not in region["region"]
    example.run(example_id, "canvas", None, None, None)
    example.run(example_id, "background", None, None, None)
    measured = example.run(example_id, "measure", None, None, None)
    assert measured["image"] == "canvas-content.png" and [p["id"] for p in measured["panels"]] == [f"p{i + 1}" for i in range(len(measured["panels"]))]
    assert all("content_share" in p and "text_height" in p for p in measured["panels"]) and measured["warnings"] == []
    assert len(measured["proposed"]["canvas-figures"]) == 1 and len(measured["proposed"]["canvas-slicers"]) == 3
    figures = measured["proposed"]["canvas-figures"][0]
    looked = example.run(example_id, "measure", None, ",".join(str(v) for v in figures), None, crop=True)
    assert looked["region"]["content_share"] > 0.5 and Path(looked["look"]).is_file() and Path(looked["look"]).parent == stage / example.LOOK_DIR
    assert design.load(Path(looked["look"])).size[0] == (figures[2] - figures[0]) * (design.LOOK_SCALE if figures[2] - figures[0] < design.LOOK_MIN else 1)
    again = example.run(example_id, "measure", None, None, None, raw_image=True)
    assert again["image"] == "raw" and again["size"] == [1020, 620]
    assert example.run(example_id, None, None, None, None)["pending"] and not (stage / example.STAGE_FILE).read_text().count("measure")


def test_cli_parses_example():
    args = cli.parser().parse_args(["example", "abc", "layers", "--layer", "slicers", "--box", "0,1,2,3"])
    assert (args.example, args.action, args.layer, args.box, args.file, args.steps) == ("abc", "layers", "slicers", "0,1,2,3", None, False)
    assert cli.parser().parse_args(["example", "abc", "layers", "--layer", "canvas-chart-area", "--box", "none"]).layer == "canvas-chart-area"
    words = ["example", "abc", "layers", "--layer", "figures", "--keep", "p2", "--drop", "p3", "--exclude", "1,2,3,4", "--add", "5,6,7,8"]
    args = cli.parser().parse_args(words)
    assert (args.layer, args.keep, args.drop, args.exclude, args.add) == ("figures", "p2", "p3", "1,2,3,4", "5,6,7,8")
    args = cli.parser().parse_args(["example", "abc", "measure", "--box", "1,2,3,4", "--crop", "--raw"])
    assert (args.action, args.crop, args.raw, args.row, args.column) == ("measure", True, True, None, None)
    args = cli.parser().parse_args(["example", "abc", "measure", "--row", "36", "--column", "7"])
    assert (args.row, args.column) == (36, 7)
    assert cli.parser().parse_args(["example", "--steps"]).steps is True and cli.parser().parse_args(["example"]).example is None
    assert cli.parser().parse_args(["example", "--file", "x.png"]).file == "x.png"
