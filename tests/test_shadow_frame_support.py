import pytest
from PIL import Image, ImageDraw, ImageFilter

from spotultra.core.design import shades
from spotultra.core.design.framing import canvas as framing_canvas
from spotultra.core.design.framing import frames as framing_frames
from spotultra.core.design.framing import surround as framing_surround


def _framed_shadow(size, blur, offset):
    width, height = size
    bounds = (24, 20, width - 25, height - 21)
    shadow = Image.new("L", size)
    ImageDraw.Draw(shadow).rectangle(tuple(value + offset[index % 2] for index, value in enumerate(bounds)), fill=120)
    shadow = shadow.filter(ImageFilter.GaussianBlur(blur))
    image = Image.composite(Image.new("RGB", size, (90, 90, 90)), Image.new("RGB", size, "white"), shadow)
    draw = ImageDraw.Draw(image)
    draw.rectangle(bounds, fill=(65, 85, 125))
    draw.rectangle((28, 24, width - 29, height - 25), fill=(235, 240, 246))
    draw.text((50, 40), "Canvas content", fill=(25, 30, 40))
    return image, bounds


@pytest.mark.parametrize("blur", [2, 4, 8])
@pytest.mark.parametrize("offset", [(0, 0), (3, 4)])
def test_smooth_frame_shadows_are_supported_without_erasing_report_content(blur, offset):
    image, outer = _framed_shadow((640, 420), blur, offset)
    assert framing_surround.canvas_surround(image, (outer[0], outer[1], outer[2] + 1, outer[3] + 1))
    assert framing_canvas.canvas_box(image) == (28, 24, 612, 396)


@pytest.mark.parametrize("side", ["top", "bottom", "left", "right"])
def test_a_shadow_does_not_allow_detached_exterior_text_to_be_discarded(side):
    image, outer = _framed_shadow((640, 420), 4, (3, 4))
    draw = ImageDraw.Draw(image)
    locations = {"top": (180, 3), "bottom": (180, 410), "left": (2, 150), "right": (625, 150)}
    draw.text(locations[side], "INFO", fill=(70, 70, 70))
    assert not framing_surround.canvas_surround(image, (outer[0], outer[1], outer[2] + 1, outer[3] + 1))
    assert framing_canvas.canvas_box(image) == (0, 0, 640, 420)


def test_coloured_exterior_content_is_not_a_neutral_frame_shadow():
    image, outer = _framed_shadow((640, 420), 4, (0, 0))
    ImageDraw.Draw(image).rectangle((200, 3, 300, 18), fill=(70, 120, 220))
    assert not framing_surround.canvas_surround(image, (outer[0], outer[1], outer[2] + 1, outer[3] + 1))
    assert framing_canvas.canvas_box(image) == (0, 0, 640, 420)


@pytest.mark.parametrize("ring", [(65, 100, 220), (110, 100, 90)])
def test_frame_colour_can_be_reused_for_report_marks(ring):
    image = Image.new("RGB", (640, 420), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((14, 14, 625, 405), fill=ring)
    draw.rectangle((20, 20, 619, 399), fill=(240, 241, 245))
    for left in (60, 200, 340, 480):
        draw.rectangle((left, 120, left + 60, 300), fill=ring)
    found = framing_frames.tone_frame(image, shades.canvas_colour(image, (0, 0, *image.size)))
    assert found is not None and found[0] == (20, 20, 620, 400)
    assert framing_canvas.canvas_box(image) == (20, 20, 620, 400)
