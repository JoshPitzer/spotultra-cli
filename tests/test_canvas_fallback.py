import pytest
from PIL import Image, ImageDraw

from spotultra.core.design import shades
from spotultra.core.design.framing import canvas as framing_canvas
from spotultra.core.design.framing import frames as framing_frames

WHITE = (254, 254, 254)
PALE = (247, 248, 249)
INK = (30, 30, 40)


@pytest.mark.parametrize("size", [(1000, 800), (800, 600)])
@pytest.mark.parametrize("plane_share", [0.5625, 0.6875])
def test_a_dominant_upper_plane_cannot_discard_detached_thin_table_rows(size, plane_share):
    w, h = size
    image = Image.new("RGB", size, WHITE)
    draw = ImageDraw.Draw(image)
    end = round(h * plane_share)
    draw.rectangle((0, 0, w - 1, end - 1), fill=PALE)
    draw.rectangle((20, 20, w // 2, 55), fill=INK)
    for index, left in enumerate((40, w // 3, 2 * w // 3)):
        draw.rectangle((left, 100 + 35 * index, left + w // 6, end - 40), fill=(30, 120, 220))
    row_height = max(4, round(h * 0.01125))
    for row in range(6):
        top = round(h * 0.7875) + row * round(h * 0.03125)
        for left in range(30, w - 60, max(40, w // 11)):
            draw.rectangle((left, top, left + 24, top + row_height - 1), fill=INK)
    assert framing_frames.framed_box(image, shades.canvas_colour(image, (0, 0, w, h))) is None
    assert framing_canvas.canvas_box(image) == (0, 0, w, h)


def test_a_large_inset_plane_does_not_make_sparse_footer_content_an_outer_margin():
    image = Image.new("RGB", (1000, 800), WHITE)
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 959, 639), fill=PALE)
    draw.rectangle((80, 80, 500, 100), fill=INK)
    for left in (80, 380, 680):
        draw.rectangle((left, 250, left + 160, 500), fill=(30, 120, 220))
    draw.text((50, 710), "A separate footer still belongs to the report", fill=INK)
    assert framing_canvas.canvas_box(image) == (0, 0, 1000, 800)


def test_an_exterior_cannot_be_a_tone_frame_when_it_contains_report_content():
    image = Image.new("RGB", (1000, 800), WHITE)
    draw = ImageDraw.Draw(image)
    draw.rectangle((125, 60, 874, 739), fill=(220, 225, 235))
    draw.text((30, 20), "Report header outside the dominant panel", fill=INK)
    draw.text((30, 770), "Footer detail", fill=INK)
    assert framing_frames.framed_box(image, shades.canvas_colour(image, (0, 0, 1000, 800))) is None
    assert framing_canvas.canvas_box(image) == (0, 0, 1000, 800)


def test_a_solid_surround_and_separate_uniform_chrome_can_still_bound_a_canvas():
    image = Image.new("RGB", (1000, 640), WHITE)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 999, 35), fill=(40, 40, 48))
    draw.rectangle((30, 60, 969, 619), fill=(245, 242, 248))
    for left in (50, 510):
        for top in (85, 330):
            draw.rectangle((left, top, left + 420, top + 220), fill=WHITE)
    assert framing_canvas.canvas_box(image) == (30, 60, 970, 620)
