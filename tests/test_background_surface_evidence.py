import pytest
from PIL import Image, ImageDraw

from spotultra.core.design import shades
from spotultra.core.design.margins import background as margins_background
from spotultra.errors import ProjectError

PALE = (241, 243, 247)
SIDE = (104, 110, 119)
BLUE = (30, 110, 190)


@pytest.mark.parametrize("edge", ["left", "right"])
@pytest.mark.parametrize("size", [(480, 300), (960, 600)])
def test_persistent_sidebar_paint_stays_local_and_loses_its_content(edge, size):
    w, h = size
    width = w // 8
    left = 0 if edge == "left" else w - width
    canvas = Image.new("RGB", size, PALE)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((left, 0, left + width - 1, h - 1), fill=SIDE)
    draw.rectangle((left, h // 20, left + width - 1, h // 6), fill=BLUE)
    draw.rectangle((left, h // 3, left + width - 1, 2 * h // 5), fill="white")
    for top in (h // 2, 2 * h // 3, 4 * h // 5):
        draw.text((left + width // 4, top), "PAGE", fill="white")
    main_left = width + 20 if edge == "left" else 20
    draw.rectangle((main_left, 30, main_left + w // 2, h - 30), fill="white")
    before = canvas.tobytes()

    background, finding = margins_background.background(canvas)

    assert canvas.tobytes() == before
    assert finding["colour"] == shades.hex_colour(PALE)
    assert finding["bands"] == [] and finding["varies_across"]
    assert finding["side_surfaces"] == [{"box": [left, 0, left + width, h], "colour": shades.hex_colour(SIDE)}]
    for y in (0, h // 10, h // 3, h // 2, h - 1):
        assert background.getpixel((left + width // 2, y)) == SIDE
        assert background.getpixel((w // 2, y)) == PALE


@pytest.mark.parametrize("edge", ["left", "right"])
@pytest.mark.parametrize("decoration", ["shadow", "dots"])
def test_local_margin_decoration_cannot_create_a_canvas_wide_band(edge, decoration):
    canvas = Image.new("RGB", (500, 320), PALE)
    draw = ImageDraw.Draw(canvas)
    left = 0 if edge == "left" else 460
    if decoration == "shadow":
        draw.rectangle((left, 12, left + 39, 35), fill=(214, 217, 222))
    else:
        for top in (18, 31, 44):
            for x in range(left + 2, left + 35, 10):
                draw.ellipse((x, top, x + 7, top + 7), fill=(248, 222, 175))
    draw.rectangle((40, 70, 460, 280), fill="white")

    background, finding = margins_background.background(canvas)

    assert finding["kind"] == "colour" and finding["bands"] == []
    assert "side_surfaces" not in finding
    assert background.getcolors() == [(500 * 320, PALE)]


def test_supported_horizontal_bands_survive_one_contaminated_margin():
    canvas = Image.new("RGB", (500, 320), PALE)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, 499, 59), fill=BLUE)
    draw.rectangle((0, 15, 25, 35), fill="white")

    background, finding = margins_background.background(canvas)

    assert background.getpixel((250, 25)) == BLUE
    assert background.getpixel((250, 150)) == PALE
    assert len(finding["bands"]) == 1
    assert finding["bands"][0]["colour"] == shades.hex_colour(BLUE)


def test_full_width_header_remains_over_a_local_sidebar_surface():
    canvas = Image.new("RGB", (600, 400), PALE)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((0, 0, 79, 399), fill=SIDE)
    draw.rectangle((0, 0, 599, 59), fill=BLUE)
    draw.rectangle((12, 100, 65, 120), fill="white")

    background, finding = margins_background.background(canvas)

    assert finding["side_surfaces"] == [{"box": [0, 60, 80, 400], "colour": shades.hex_colour(SIDE)}]
    assert background.getpixel((40, 30)) == background.getpixel((300, 30)) == BLUE
    assert background.getpixel((40, 110)) == SIDE
    assert background.getpixel((300, 110)) == PALE


def test_smooth_horizontal_variation_is_not_made_into_a_sidebar():
    canvas = Image.new("RGB", (500, 320))
    for x in range(canvas.width):
        canvas.paste((240 - x // 10, 240 - x // 10, 240 - x // 10), (x, 0, x + 1, canvas.height))

    _, finding = margins_background.background(canvas)

    assert finding["varies_across"] and finding["kind"] == "image"
    assert "side_surfaces" not in finding


def test_explicit_flat_background_is_a_native_size_recorded_colour():
    canvas = Image.new("RGB", (17, 11), BLUE)
    before = canvas.tobytes()

    background, finding = margins_background.background(canvas, frame_cleanup={"sample_excludes": [[0, 0, 17, 11]]}, colour="#e9EDF1")

    assert canvas.tobytes() == before
    assert background.size == canvas.size and background.mode == "RGB"
    assert background.getcolors() == [(17 * 11, (233, 237, 241))]
    assert finding["kind"] == "colour" and finding["colour"] == "#E9EDF1"
    assert finding["bands"] == [] and not finding["varies_across"]
    assert "sampling_uncertainty" not in finding


@pytest.mark.parametrize("colour", ["white", "#FFF", "#GG0000", "#11223344", "112233", " #112233", 123])
def test_explicit_flat_background_rejects_non_hex_colours(colour):
    with pytest.raises(ProjectError, match="#RRGGBB"):
        margins_background.background(Image.new("RGB", (1, 1)), colour=colour)
