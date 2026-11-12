import pytest
from PIL import Image, ImageDraw, ImageFilter

from spotultra.core.design import shades
from spotultra.core.design.framing import boxes as framing_boxes
from spotultra.core.design.framing import canvas as framing_canvas
from spotultra.core.design.framing import cleanup as framing_cleanup
from spotultra.core.design.margins import background as margins_background

BLUE = (135, 200, 230)
INK = (25, 30, 40)
LAVENDER = (183, 182, 229)
ZERO_CORNERS = dict.fromkeys(("top_left", "top_right", "bottom_left", "bottom_right"), 0)


def test_square_outer_frame_can_have_a_proven_rounded_inner_canvas():
    image = Image.new("RGB", (800, 500), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 10, 789, 489), fill=LAVENDER)
    draw.rounded_rectangle((24, 20, 775, 479), radius=24, fill="white")
    draw.rectangle((46, 34, 50, 40), fill=LAVENDER)
    original = image.tobytes()
    box = framing_canvas.canvas_box(image)
    canvas, cleanup = framing_cleanup.clean_frame_corners(image, box)
    assert box == (24, 20, 776, 480)
    assert {region["corner"] for region in cleanup["regions"]} == set(ZERO_CORNERS)
    assert cleanup["uncertain"] == []
    assert canvas.getpixel((46 - box[0], 34 - box[1])) == LAVENDER
    assert image.tobytes() == original
    background, finding = margins_background.background(canvas, cleanup["corners"], cleanup)
    assert background.size == canvas.size and finding["kind"] == "colour"
    assert finding["bands"] == [] and finding["sampling_uncertainty"] == []
    assert background.getpixel((canvas.width // 2, canvas.height - 3)) == (255, 255, 255)


@pytest.mark.parametrize("footer", [False, True])
def test_unresolved_frame_connected_content_is_excluded_from_same_row_samples(footer):
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 8, 623, 407), radius=30, fill=BLUE, outline=INK, width=3)
    draw.line((15, 400, 80, 345), fill=INK, width=5)
    draw.line((620, 400, 555, 345), fill=INK, width=5)
    footer_colour = (60, 70, 90)
    if footer:
        draw.rectangle((15, 370, 620, 390), fill=footer_colour)
    box = framing_canvas.canvas_box(image)
    canvas, cleanup = framing_cleanup.clean_frame_corners(image, box)
    assert {entry["corner"] for entry in cleanup["uncertain"]} >= {"bottom_left", "bottom_right"}
    before = canvas.tobytes()
    background, finding = margins_background.background(canvas, cleanup["corners"], cleanup)
    assert canvas.tobytes() == before
    assert background.getpixel((canvas.width // 2, canvas.height - 7)) == BLUE
    assert finding["sampling_uncertainty"] == []
    if footer:
        assert background.getpixel((canvas.width // 2, 365)) == footer_colour
        assert any(band["colour"] == shades.hex_colour(footer_colour) for band in finding["bands"])
    else:
        assert finding["kind"] == "colour" and finding["bands"] == []


@pytest.mark.parametrize("full_width", [False, True])
def test_frame_coloured_footer_requires_support_beyond_the_excluded_corners(full_width):
    canvas = Image.new("RGB", (600, 360), "white")
    draw = ImageDraw.Draw(canvas)
    if full_width:
        draw.rectangle((0, 330, 599, 359), fill=LAVENDER)
    else:
        draw.rectangle((0, 330, 29, 359), fill=LAVENDER)
        draw.rectangle((570, 330, 599, 359), fill=LAVENDER)
    cleanup = {"sample_excludes": [[0, 330, 30, 360], [570, 330, 600, 360]]}
    before = canvas.tobytes()
    background, finding = margins_background.background(canvas, ZERO_CORNERS, cleanup)
    assert canvas.tobytes() == before
    expected = LAVENDER if full_width else (255, 255, 255)
    assert background.getpixel((300, 350)) == expected
    assert finding["sampling_uncertainty"] == []
    assert finding["kind"] == ("image" if full_width else "colour")
    assert bool(finding["bands"]) == full_width


@pytest.mark.parametrize("size", [(1, 1), (1, 2), (2, 1)])
def test_missing_unmasked_samples_stay_explicitly_uncertain_for_small_rasters(size):
    canvas = Image.new("RGB", size, "white")
    cleanup = {"sample_excludes": [[0, 0, *size]]}
    background, finding = margins_background.background(canvas, ZERO_CORNERS, cleanup)
    assert background.size == size
    assert finding["bands"] == [] and finding["kind"] == "image"
    assert finding["sampling_uncertainty"] == [{"rows": [0, size[1]], "reason": "insufficient_unmasked_margin_samples"}]


def test_empty_frame_sampling_metadata_preserves_ordinary_background_results():
    canvas = Image.new("RGB", (400, 240), "white")
    ImageDraw.Draw(canvas).rectangle((0, 0, 399, 39), fill=BLUE)
    usual, finding = margins_background.background(canvas)
    with_metadata, actual = margins_background.background(canvas, None, {"sample_excludes": []})
    assert with_metadata.tobytes() == usual.tobytes()
    assert actual == finding


def test_one_convex_corner_shape_is_uncertain_without_other_corner_support():
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((12, 8, 623, 407), fill=BLUE, outline=INK, width=3)
    draw.rectangle((15, 11, 38, 34), fill=INK)
    draw.ellipse((15, 11, 63, 59), fill=BLUE)
    box = framing_canvas.canvas_box(image)
    before = framing_boxes.crop(image, box)
    canvas, cleanup = framing_cleanup.clean_frame_corners(image, box)
    assert canvas.tobytes() == before.tobytes()
    assert cleanup["removed_pixels"] == 0
    assert cleanup["corner_evidence"]["top_left"]["inner_surface"]["supported"]
    assert {entry["corner"] for entry in cleanup["uncertain"]} == {"top_left"}


def test_square_frame_keeps_a_disconnected_corner_letter():
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((12, 8, 623, 407), fill=BLUE, outline=INK, width=3)
    draw.text((22, 18), "A", fill=INK)
    box = framing_canvas.canvas_box(image)
    before = framing_boxes.crop(image, box)
    canvas, cleanup = framing_cleanup.clean_frame_corners(image, box)
    assert canvas.tobytes() == before.tobytes()
    assert cleanup["removed_pixels"] == 0 and cleanup["uncertain"] == []


def test_inner_surface_counterevidence_keeps_blurred_connected_corner_content():
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 8, 623, 407), radius=14, fill=BLUE, outline=INK, width=3)
    draw.polygon(((15, 11), (31, 11), (15, 27)), fill=INK)
    image = image.filter(ImageFilter.GaussianBlur(0.6))
    box = framing_canvas.canvas_box(image)
    before = framing_boxes.crop(image, box)
    canvas, cleanup = framing_cleanup.clean_frame_corners(image, box)
    assert {entry["corner"] for entry in cleanup["uncertain"]} >= {"top_left"}
    assert canvas.crop((0, 0, 30, 30)).tobytes() == before.crop((0, 0, 30, 30)).tobytes()
