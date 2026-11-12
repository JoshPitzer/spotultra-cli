import pytest
from PIL import Image, ImageDraw

from spotultra.core.design.margins import background as margins_background

WHITE = (255, 255, 255)
PURPLE = (65, 43, 183)
TINT = (241, 242, 246)


@pytest.mark.parametrize("radius", [0, 14, 30])
def test_coloured_header_corners_do_not_pull_status_content_into_background(radius):
    report = Image.new("RGB", (480, 300), WHITE)
    draw = ImageDraw.Draw(report)
    draw.rectangle((0, 0, 479, 49), fill=PURPLE)
    draw.rectangle((24, 14, 220, 34), fill=WHITE)
    draw.rectangle((340, 70, 465, 112), fill=PURPLE)
    draw.rectangle((40, 150, 430, 250), fill=TINT)
    mask = Image.new("L", report.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 479, 299), radius=radius, fill=255)
    canvas = Image.new("RGB", report.size)
    canvas.paste(report, mask=mask)

    background, finding = margins_background.background(canvas)

    assert all(abs(found - radius) <= 6 for found in finding["corners"].values()), finding["corners"]
    assert background.getpixel((240, 20)) == PURPLE
    assert background.getpixel((240, 90)) == WHITE
    assert background.getpixel((240, 200)) == WHITE
    assert len(finding["bands"]) == 1
    assert finding["bands"][0]["from"] == 0 and finding["bands"][0]["to"] == pytest.approx(1 / 6, abs=0.01)


def test_square_corners_are_not_inferred_from_content_on_the_diagonal():
    canvas = Image.new("RGB", (400, 250), WHITE)
    draw = ImageDraw.Draw(canvas)
    for box in ((20, 20, 80, 80), (320, 20, 380, 80), (20, 170, 80, 230), (320, 170, 380, 230)):
        draw.rectangle(box, fill=PURPLE)

    background, finding = margins_background.background(canvas)

    assert finding["corners"] == dict.fromkeys(("top_left", "top_right", "bottom_left", "bottom_right"), 0)
    assert finding["kind"] == "colour" and finding["bands"] == []
    assert background.getpixel((200, 125)) == WHITE
