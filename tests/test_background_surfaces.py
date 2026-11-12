import json

import pytest
from PIL import Image, ImageDraw

from spotultra.core.design.margins import background as margins_background
from spotultra.core.design.margins import surfaces as margins_surfaces
from spotultra.errors import ProjectError


@pytest.mark.parametrize("size", [(400, 300), (800, 600)])
def test_chosen_rounded_shared_surface_retains_exterior_and_clean_interior(size):
    w, h = size
    canvas = Image.new("RGB", size, (20, 30, 55))
    draw = ImageDraw.Draw(canvas)
    box = [w // 10, h // 5, w - w // 20, h - h // 20]
    draw.rounded_rectangle(box, radius=12, fill=(230, 231, 234))
    draw.rectangle((w // 5, h // 3, w // 2, h // 2), fill="white")
    draw.text((w // 4, h // 3 + 10), "Metrics", fill="black")
    before = canvas.tobytes()
    surface = margins_surfaces.parse_surface(json.dumps({"box": box, "colour": "#E6E7EA", "radius": 12}), size)

    background, finding = margins_background.background(canvas, colour="#141E37", surfaces=[surface])

    assert canvas.tobytes() == before
    assert background.mode == "RGB" and background.size == canvas.size
    assert background.getpixel((0, 0)) == (20, 30, 55)
    assert background.getpixel((w // 3, h // 2)) == (230, 231, 234)
    assert background.getpixel((box[0], box[1])) == (20, 30, 55)
    assert background.getpixel((box[2], h // 2)) == (20, 30, 55)
    assert finding["chosen_surfaces"] == [surface]
    assert finding["chosen_colour"] == "#141E37" and finding["colour"] == "#E6E7EA"
    assert finding["kind"] == "image" and finding["varies_down"] and finding["varies_across"]


def test_surfaces_overlay_in_order_without_replacing_the_automatic_header():
    canvas = Image.new("RGB", (400, 300), (242, 244, 248))
    ImageDraw.Draw(canvas).rectangle((0, 0, 399, 39), fill=(95, 120, 160))
    surfaces = [
        margins_surfaces.parse_surface('{"box":[0,40,60,300],"colour":"#E3E3EE"}', canvas.size),
        margins_surfaces.parse_surface('{"box":[10,80,50,120],"colour":"#CAD4E0","radius":4}', canvas.size),
    ]

    background, finding = margins_background.background(canvas, surfaces=surfaces)

    assert background.getpixel((30, 20)) == (95, 120, 160)
    assert background.getpixel((30, 60)) == (227, 227, 238)
    assert background.getpixel((30, 100)) == (202, 212, 224)
    assert background.getpixel((100, 100)) == (242, 244, 248)
    assert finding["chosen_surfaces"] == surfaces and finding["kind"] == "image"


def test_full_canvas_surface_can_record_a_flat_result():
    canvas = Image.new("RGB", (40, 30), "white")
    ImageDraw.Draw(canvas).rectangle((0, 0, 39, 9), fill="navy")
    surface = margins_surfaces.parse_surface('{"box":[0,0,40,30],"colour":"#e8eef9"}')

    background, finding = margins_background.background(canvas, surfaces=[surface])

    assert background.getcolors() == [(1200, (232, 238, 249))]
    assert finding["kind"] == "colour" and not finding["varies_down"] and not finding["varies_across"]
    assert finding["colour"] == "#E8EEF9" and finding["bands"] == []
    assert "side_surfaces" not in finding


def test_subtle_vertical_variation_is_not_mislabeled_as_flat_colour():
    canvas = Image.new("RGB", (320, 240))
    for y in range(canvas.height):
        shade = y // 30
        canvas.paste((224 + shade, 234 + shade, 248), (0, y, canvas.width, y + 1))

    background, finding = margins_background.background(canvas)

    assert background.getpixel((160, 20)) != background.getpixel((160, 200))
    assert finding["bands"] == []
    assert finding["kind"] == "image" and finding["varies_down"]
    assert not finding["varies_across"]


@pytest.mark.parametrize("edge", ["left", "right"])
def test_persistent_low_contrast_side_surface_is_supported_by_its_boundary(edge):
    canvas = Image.new("RGB", (600, 400), (245, 246, 251))
    left = 0 if edge == "left" else 520
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((left, 0, left + 79, 399), fill=(233, 233, 245))
    draw.rectangle((0, 0, 599, 39), fill=(125, 143, 179))
    draw.text((left + 15, 100), "Page", fill=(70, 75, 85))

    background, finding = margins_background.background(canvas)

    assert background.getpixel((left + 40, 200)) == (233, 233, 245)
    assert background.getpixel((300, 200)) == (245, 246, 251)
    assert finding["side_surfaces"] == [{"box": [left, 40, left + 80, 400], "colour": "#E9E9F5"}]


@pytest.mark.parametrize(
    "text",
    [
        '{"box":[0,0,10,10],"colour":"#fff"}',
        '{"box":[0,0,10,10],"colour":"red"}',
        '{"box":[0,0,10,10],"colour":"#112233","radius":-1}',
        '{"box":[0,0,10,10],"colour":"#112233","radius":5.5}',
        '{"box":[0,0,10,10],"colour":"#112233","radius":6}',
        '{"box":[0,0,10,10],"colour":"#112233","radius":true}',
        '{"box":[0,0,10,10],"colour":"#112233","radius":[1,2]}',
        '{"box":[-1,0,10,10],"colour":"#112233"}',
        '{"box":[0,0,0,10],"colour":"#112233"}',
        '{"box":[0,0,11,10],"colour":"#112233"}',
        '{"box":[0,0,10,10],"colour":"#112233","radius":"²"}',
        '{"box":[0,0,"²",10],"colour":"#112233"}',
        "0,0,10,10:#112233",
    ],
)
def test_surface_text_rejects_bad_geometry_colour_and_radius(text):
    with pytest.raises(ProjectError):
        margins_surfaces.parse_surface(text, (10, 10))


def test_surface_parsing_can_validate_a_recovery_record_without_canvas_io():
    assert margins_surfaces.parse_surface('{"box":[1,2,21,12],"colour":"#aBcDeF","radius":5}') == {
        "box": [1, 2, 21, 12],
        "colour": "#ABCDEF",
        "radius": [5, 5, 5, 5],
    }


@pytest.mark.parametrize(
    "surface",
    [
        {"box": [0, 0, 10, 10], "colour": "#FFFFFF", "radius": True},
        {"box": [0, 0, 10, 10], "colour": "#FFFFFF", "radius": 2.0},
        {"box": [False, 0, 10, 10], "colour": "#FFFFFF", "radius": 0},
        {"box": [0, 0, 11, 10], "colour": "#FFFFFF", "radius": 0},
        {"box": [0, 0, 10, 10], "colour": "#FFFFFF", "radius": 0, "unexpected": True},
    ],
)
def test_background_validates_normalized_surface_choices(surface):
    with pytest.raises(ProjectError):
        margins_background.background(Image.new("RGB", (10, 10)), surfaces=[surface])


def test_full_surface_reconciles_prior_bands_side_geometry_and_uncertainty():
    canvas = Image.new("RGB", (500, 320), "white")
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, 59, 319), fill=(95, 100, 120))
    draw.rectangle((0, 0, 499, 29), fill=(30, 80, 140))
    cleanup = {"sample_excludes": [[0, 310, 500, 320]]}

    background, finding = margins_background.background(
        canvas, frame_cleanup=cleanup, surfaces=[margins_surfaces.parse_surface('{"box":[0,0,500,320],"colour":"#EEEEF4"}')]
    )

    assert background.getcolors() == [(160000, (238, 238, 244))]
    assert finding["kind"] == "colour" and finding["colour"] == "#EEEEF4"
    assert finding["bands"] == [] and finding["sampling_uncertainty"] == []
    assert "side_surfaces" not in finding


def test_partial_surface_updates_side_colour_without_discarding_other_rows_uncertainty():
    canvas = Image.new("RGB", (500, 320), "white")
    ImageDraw.Draw(canvas).rectangle((0, 0, 59, 319), fill=(95, 100, 120))
    cleanup = {"sample_excludes": [[0, 310, 500, 320]]}

    _, finding = margins_background.background(
        canvas, frame_cleanup=cleanup, surfaces=[margins_surfaces.parse_surface('{"box":[0,0,60,320],"colour":"#C8C8E0"}')]
    )

    assert finding["side_surfaces"] == [{"box": [0, 0, 60, 320], "colour": "#C8C8E0"}]
    assert finding["sampling_uncertainty"] == [{"rows": [310, 320], "reason": "insufficient_unmasked_margin_samples"}]


def test_only_fully_covered_uncertain_rows_are_resolved():
    canvas = Image.new("RGB", (80, 50), "white")
    cleanup = {"sample_excludes": [[0, 30, 80, 50]]}
    surfaces = [
        margins_surfaces.parse_surface('{"box":[0,30,40,50],"colour":"#EEEEEE"}'),
        margins_surfaces.parse_surface('{"box":[40,35,80,45],"colour":"#EEEEEE"}'),
    ]

    _, finding = margins_background.background(canvas, frame_cleanup=cleanup, surfaces=surfaces)

    assert finding["sampling_uncertainty"] == [
        {"rows": [30, 35], "reason": "insufficient_unmasked_margin_samples"},
        {"rows": [45, 50], "reason": "insufficient_unmasked_margin_samples"},
    ]


@pytest.mark.parametrize("edge", ["left", "right"])
def test_visible_side_evidence_respects_overlapping_header_and_gap(edge):
    width, height = 640, 420
    left = 0 if edge == "left" else 550
    right = left + 90
    surfaces = [
        {"box": [left, 0, right, 165], "colour": "#969DA5", "radius": [0, 0, 18, 0]},
        {"box": [left, 205, right, height], "colour": "#969DA5", "radius": [0, 18, 0, 0]},
        {"box": [0, 0, width, 45], "colour": "#526677"},
    ]

    image, finding = margins_background.background(Image.new("RGB", (width, height), "white"), colour="#F0F1F2", surfaces=surfaces)

    assert image.getpixel((left + 40, 30)) == (82, 102, 119)
    assert image.getpixel((left + 40, 185)) == (240, 241, 242)
    assert finding["side_surfaces"] == [
        {"box": [left, 45, right, 165], "colour": "#969DA5"},
        {"box": [left, 205, right, height], "colour": "#969DA5"},
    ]
