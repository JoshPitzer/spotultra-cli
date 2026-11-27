import pytest
from PIL import Image, ImageDraw, ImageFilter

from spotultra import config, datafiles
from spotultra.core.design import measure
from spotultra.core.design.framing import boxes as framing_boxes
from spotultra.core.design.framing import canvas as framing_canvas
from spotultra.core.design.framing import cleanup as framing_cleanup
from spotultra.core.design.framing import frames as framing_frames
from spotultra.core.design.framing import rounding as framing_rounding


@pytest.mark.parametrize("surround", [(10, 8, 20, 14), (24, 12, 12, 26)])
@pytest.mark.parametrize("ink", [False, True])
def test_thin_rounded_frame_ends_at_local_surface_with_varied_bottom(surround, ink):
    w, h = 640, 420
    left, top, right, bottom = surround
    border = 3
    outer = (left, top, w - right - 1, h - bottom - 1)
    expected = (left + border, top + border, w - right - border, h - bottom - border)
    image = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(outer, radius=14, fill=(135, 200, 230), outline=(25, 30, 40), width=border)
    draw.rectangle((expected[0] + 8, expected[1] + 8, expected[2] - 9, expected[1] + 50), fill="white")
    draw.rectangle((expected[0] + 8, expected[3] - 90, expected[2] - 9, expected[3] - 14), fill="white")
    draw.rectangle((expected[0] + 12, expected[3] - 32, expected[2] - 13, expected[3] - 22), fill=(40, 40, 45))
    if ink:
        draw.rectangle((expected[0] + 25, expected[1] + 75, expected[2] - 26, expected[1] + 180), fill=(25, 30, 40))
    box, _ = framing_canvas.canvas_choice(image)
    assert box == expected
    assert box[3] > expected[3] - 14
    assert framing_boxes.crop(image, box).getpixel((20, box[3] - box[1] - 26)) == (40, 40, 45)


@pytest.mark.parametrize("blur", [0.3, 0.6])
def test_antialiased_thin_frame_does_not_scan_through_the_bottom_background(blur):
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 8, 623, 407), radius=14, fill=(135, 200, 230), outline=(25, 30, 40), width=3)
    draw.rectangle((24, 30, 610, 90), fill="white")
    draw.rectangle((24, 290, 610, 385), fill="white")
    image = image.filter(ImageFilter.GaussianBlur(blur))
    box, _ = framing_canvas.canvas_choice(image)
    assert all(abs(actual - expected) <= 2 for actual, expected in zip(box, (15, 11, 621, 405), strict=True)), box


def test_a_dark_full_bleed_header_is_not_an_enclosing_perimeter_frame():
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 639, 70), fill=(25, 30, 40))
    draw.rectangle((20, 120, 300, 400), fill=(135, 200, 230))
    draw.rectangle((340, 120, 620, 400), fill=(135, 200, 230))
    assert framing_frames.framed_box(image, (255, 255, 255)) is None


@pytest.mark.parametrize("border", [1, 5])
def test_varied_report_inside_a_thin_frame_below_separate_window_chrome(border):
    image = Image.new("RGB", (640, 440), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 639, 20), fill=(25, 30, 40))
    draw.rounded_rectangle((20, 40, 619, 419), radius=12, fill=(135, 200, 230), outline=(25, 30, 40), width=border)
    draw.rectangle((40, 60, 600, 120), fill="white")
    draw.rectangle((40, 290, 600, 390), fill="white")
    assert framing_canvas.canvas_box(image) == (20 + border, 40 + border, 620 - border, 420 - border)


def test_full_bleed_side_and_footer_bands_do_not_make_a_content_panel_the_canvas():
    image = Image.new("RGB", (800, 520), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 48, 519), fill=(25, 30, 40))
    draw.rectangle((0, 471, 799, 519), fill=(25, 30, 40))
    draw.rectangle((90, 60, 710, 400), fill=(170, 210, 235))
    assert framing_frames.framed_box(image, (170, 210, 235)) is None


def test_raw_ruler_exposes_the_same_perimeter_proposal_as_canvas_detection():
    image = Image.new("RGB", (640, 420), "white")
    ImageDraw.Draw(image).rounded_rectangle((12, 8, 623, 407), radius=14, fill=(135, 200, 230), outline=(25, 30, 40), width=3)
    box = framing_canvas.canvas_box(image)
    measured = measure.frame(image, box)
    candidate = measured["frame_candidate"]
    assert candidate["accepted"]
    assert candidate["box"] == list(box)
    assert list(candidate["sides"]) == ["left", "right", "top", "bottom"]
    assert all(candidate["sides"][side]["inner_depth"] == measured[side]["canvas_at"] for side in candidate["sides"])


@pytest.mark.parametrize("matte,rgb", [("#FFFFFF", (255, 255, 255)), ("#204060", (32, 64, 96))])
def test_corner_cleanup_preserves_bbox_geometry_and_disconnected_nearby_content(matte, rgb, monkeypatch):
    monkeypatch.setitem(config.data(*datafiles.DESIGN_FRAMING), "matte", matte)
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 8, 623, 407), radius=14, fill=(135, 200, 230), outline=(25, 30, 40), width=3)
    frame = image.copy()
    draw.rectangle((27, 18, 29, 20), fill=(25, 30, 40))
    original = image.tobytes()
    box = framing_canvas.canvas_box(image)
    exact = framing_boxes.crop(image, box)
    cleaned, evidence = framing_cleanup.clean_frame_corners(image, box)
    assert evidence["matte"] == matte
    assert cleaned.mode == "RGB" and cleaned.size == exact.size
    assert evidence["explicit_frame"] and evidence["removed_pixels"] > 0
    assert evidence["source_corners"] == framing_rounding.corners(exact)
    assert all(value > 0 for value in evidence["corners"].values())
    assert cleaned.getpixel((27 - box[0], 18 - box[1])) == (25, 30, 40)
    assert image.tobytes() == original
    exterior = {i for i, pixel in enumerate(frame.crop(box).getdata()) if pixel == (25, 30, 40)}
    changes = {i for i, (before, after) in enumerate(zip(exact.getdata(), cleaned.getdata(), strict=True)) if before != after}
    assert changes
    assert changes == exterior
    for i in changes:
        x, y = i % cleaned.width, i // cleaned.width
        assert cleaned.getpixel((x, y)) == rgb
        assert any(region["box"][0] <= x < region["box"][2] and region["box"][1] <= y < region["box"][3] for region in evidence["regions"])


def test_corner_cleanup_keeps_frame_connected_interior_content_when_ambiguous():
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 8, 623, 407), radius=14, fill=(135, 200, 230), outline=(25, 30, 40), width=3)
    draw.line((18, 11, 70, 50), fill=(25, 30, 40), width=2)
    box = framing_canvas.canvas_box(image)
    exact = framing_boxes.crop(image, box)
    cleaned, evidence = framing_cleanup.clean_frame_corners(image, box)
    assert {entry["corner"] for entry in evidence["uncertain"]} >= {"top_left"}
    assert cleaned.getpixel((18 - box[0], 11 - box[1])) == exact.getpixel((18 - box[0], 11 - box[1]))
    assert cleaned.getpixel((70 - box[0], 50 - box[1])) == (25, 30, 40)


def test_corner_cleanup_does_not_treat_a_square_frame_corner_glyph_as_curvature():
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((12, 8, 623, 407), fill=(135, 200, 230), outline=(25, 30, 40), width=3)
    draw.polygon(((15, 11), (30, 11), (15, 26)), fill=(25, 30, 40))
    box = framing_canvas.canvas_box(image)
    exact = framing_boxes.crop(image, box)
    cleaned, evidence = framing_cleanup.clean_frame_corners(image, box)
    assert cleaned.tobytes() == exact.tobytes()
    assert evidence["removed_pixels"] == 0
    assert {entry["corner"] for entry in evidence["uncertain"]} == {"top_left"}


def test_corner_cleanup_retains_support_for_darker_shaded_frame_corners():
    image = Image.new("RGB", (640, 420), "white")
    stroke = (45, 45, 45)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((12, 8, 623, 407), radius=14, fill=(135, 200, 230), outline=stroke, width=3)
    for left, top in ((12, 8), (600, 8), (12, 384), (600, 384)):
        for y in range(top, top + 24):
            for x in range(left, left + 24):
                if image.getpixel((x, y)) == stroke:
                    image.putpixel((x, y), (10, 15, 20))
    draw.rectangle((27, 18, 29, 20), fill=(10, 15, 20))
    box = framing_canvas.canvas_box(image)
    cleaned, evidence = framing_cleanup.clean_frame_corners(image, box)
    assert {region["corner"] for region in evidence["regions"]} == {"top_left", "top_right", "bottom_left", "bottom_right"}
    assert evidence["uncertain"] == []
    assert cleaned.getpixel((27 - box[0], 18 - box[1])) == (10, 15, 20)
