import pytest
from PIL import Image, ImageDraw

from spotultra.core.design import shades
from spotultra.core.design.framing import canvas as framing_canvas

WHITE = (254, 254, 254)
TINT = (241, 242, 246)
PURPLE = (63, 42, 181)


@pytest.mark.parametrize("size", [(900, 560), (1200, 720)])
def test_white_full_bleed_report_keeps_title_and_footer_beyond_tinted_table_rows(size):
    width, height = size
    image = Image.new("RGB", size, WHITE)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width - 1, 47), fill=PURPLE)
    draw.rectangle((24, 14, 340, 32), fill=WHITE)
    draw.rectangle((25, 78, width - 26, 105), fill=TINT)
    for top in range(150, height - 90, 44):
        draw.rectangle((25, top, width - 26, top + 21), fill=TINT)
        draw.rectangle((45, top + 6, 200, top + 13), fill=(30, 30, 40))
    assert shades.canvas_colour(image, (0, 0, width, height)) == WHITE
    assert shades.tone(image, (0, 0, width, height)) == TINT
    assert framing_canvas.canvas_choice(image) == ((0, 0, width, height), WHITE)


def test_white_canvas_still_loses_a_real_surrounding_frame_with_tinted_table_rows():
    image = Image.new("RGB", (1000, 640), (190, 190, 210))
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, 979, 619), fill=WHITE)
    draw.rectangle((20, 20, 979, 67), fill=PURPLE)
    for top in range(110, 530, 44):
        draw.rectangle((45, top, 954, top + 21), fill=TINT)
    assert framing_canvas.canvas_box(image) == (20, 20, 980, 620)


def test_nonwhite_canvas_with_white_panels_is_found_inside_white_surroundings():
    image = Image.new("RGB", (1000, 640), WHITE)
    draw = ImageDraw.Draw(image)
    canvas_colour = (245, 242, 248)
    draw.rectangle((0, 0, 999, 35), fill=(40, 40, 48))
    draw.rectangle((30, 60, 969, 619), fill=canvas_colour)
    for left in (50, 510):
        for top in (85, 330):
            draw.rectangle((left, top, left + 420, top + 220), fill=WHITE)
    assert framing_canvas.canvas_choice(image) == ((30, 60, 970, 620), canvas_colour)
