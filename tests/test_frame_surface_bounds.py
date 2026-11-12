import pytest
from PIL import Image, ImageDraw

from spotultra.core.design import shades
from spotultra.core.design.framing import canvas as framing_canvas
from spotultra.core.design.framing import frames as framing_frames


@pytest.mark.parametrize("size", [(800, 500), (1200, 720)])
@pytest.mark.parametrize("content_side", ["top", "bottom", "left", "right"])
def test_an_inset_framed_surface_cannot_discard_report_content(size, content_side):
    width, height = size
    background = (45, 50, 75)
    image = Image.new("RGB", size, background)
    draw = ImageDraw.Draw(image)
    inset = max(30, width // 20)
    draw.rectangle((inset, inset, width - inset - 1, height - inset - 1), fill=(190, 195, 205))
    draw.rectangle((inset + 10, inset + 10, width - inset - 11, height - inset - 11), fill=(246, 248, 251))
    boxes = {
        "top": (width // 4, 10, width // 2, 20),
        "bottom": (width // 4, height - 20, width // 2, height - 10),
        "left": (10, height // 4, 20, height // 2),
        "right": (width - 20, height // 4, width - 10, height // 2),
    }
    draw.rectangle(boxes[content_side], fill=(235, 235, 240))

    assert framing_frames.framed_box(image, shades.canvas_colour(image, (0, 0, *size))) is None
    assert framing_canvas.canvas_box(image) == (0, 0, *size)


def test_a_real_frame_below_uniform_window_chrome_still_has_exterior_support():
    image = Image.new("RGB", (800, 500), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 799, 19), fill=(45, 50, 75))
    draw.rectangle((20, 40, 779, 479), fill=(60, 80, 130))
    draw.rectangle((30, 50, 769, 469), fill=(230, 235, 245))
    draw.text((45, 65), "Report content", fill=(20, 30, 40))

    assert framing_canvas.canvas_box(image) == (30, 50, 770, 470)


@pytest.mark.parametrize("outside_content", [False, True])
def test_tone_frame_uses_the_same_exterior_support_as_perimeter_detection(outside_content):
    image = Image.new("RGB", (800, 500), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 759, 459), fill=(110, 100, 90))
    draw.rectangle((50, 50, 749, 449), fill=(238, 239, 240))
    if outside_content:
        draw.text((100, 12), "Report title outside the panel", fill=(30, 40, 50))

    found = framing_frames.tone_frame(image, shades.canvas_colour(image, (0, 0, *image.size)))

    if outside_content:
        assert found is None
        assert framing_canvas.canvas_box(image) == (0, 0, *image.size)
    else:
        assert found[0] == (50, 50, 750, 450)
