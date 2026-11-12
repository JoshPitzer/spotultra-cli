import pytest
from PIL import Image, ImageDraw

from spotultra.core.design import elements, rendering
from spotultra.core.design.framing import boxes as framing_boxes
from spotultra.core.design.framing import canvas as framing_canvas
from spotultra.core.design.framing import cleanup as framing_cleanup
from spotultra.core.design.framing import rounding as framing_rounding
from spotultra.core.design.margins import background as margins_background


@pytest.mark.parametrize("scale", [1, 2, 4])
def test_rounded_canvas_radius_is_measured_across_screenshot_scales(scale):
    canvas = Image.new("RGB", (400 * scale, 240 * scale), "white")
    ImageDraw.Draw(canvas).rounded_rectangle((0, 0, canvas.width - 1, canvas.height - 1), radius=100 * scale, fill=(40, 90, 140))

    found = framing_rounding.corners(canvas)

    assert all(abs(radius - 100 * scale) <= 2 * scale for radius in found.values()), found


def test_large_rounded_frame_cleanup_preserves_the_canvas_and_inner_content():
    image = Image.new("RGB", (700, 500), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((20, 20, 679, 479), radius=90, fill=(135, 200, 230), outline=(25, 30, 40), width=6)
    draw.rectangle((260, 200, 440, 300), fill="white")
    box = framing_canvas.canvas_box(image)
    original = framing_boxes.crop(image, box)

    canvas, evidence = framing_cleanup.clean_frame_corners(image, box)

    assert evidence["explicit_frame"]
    assert {region["corner"] for region in evidence["regions"]} == {"top_left", "top_right", "bottom_left", "bottom_right"}
    assert evidence["uncertain"] == []
    assert all(radius > 64 for radius in evidence["corners"].values())
    assert canvas.size == original.size
    assert canvas.getpixel((350 - box[0], 250 - box[1])) == original.getpixel((350 - box[0], 250 - box[1])) == (255, 255, 255)


@pytest.mark.parametrize("scale", [1, 2, 4])
def test_chart_palette_keeps_solid_marks_and_rejects_scaled_lettering(scale):
    canvas = Image.new("RGB", (400 * scale, 240 * scale), (240, 242, 245))
    panel = tuple(value * scale for value in (20, 20, 380, 220))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((panel[0], panel[1], panel[2] - 1, panel[3] - 1), fill="white")
    for box, colour in (((40, 80, 100, 190), (40, 90, 140)), ((140, 130, 190, 190), (170, 90, 40)), ((220, 40, 350, 42), (30, 30, 30))):
        left, top, right, bottom = (value * scale for value in box)
        draw.rectangle((left, top, right - 1, bottom - 1), fill=colour)
    layer = rendering.render(canvas, [panel], [])

    found = elements.marks(canvas, layer, panel)

    assert [mark["colour"] for mark in found] == ["#285A8C", "#AA5A28"]


@pytest.mark.parametrize("edge", ["left", "right"])
@pytest.mark.parametrize("share", [0.35, 0.45, 0.65])
@pytest.mark.parametrize("scale", [1, 2])
def test_wide_side_surface_uses_its_boundary_even_when_charts_cover_the_main_backing(edge, share, scale):
    width, height = 400 * scale, 240 * scale
    side_width = round(width * share)
    left, right = (0, side_width) if edge == "left" else (width - side_width, width)
    canvas = Image.new("RGB", (width, height), (240, 242, 245))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((left, 0, right - 1, height - 1), fill=(80, 100, 130))
    draw.rectangle((left + 10 * scale, 30 * scale, right - 10 * scale, 60 * scale), fill=(40, 90, 140))
    main_left, main_right = (right, width) if edge == "left" else (0, left)
    draw.rectangle((main_left + 10 * scale, 20 * scale, main_right - 10 * scale, height - 20 * scale), fill="white")

    background, finding = margins_background.background(canvas)

    assert finding["side_surfaces"] == [{"box": [left, 0, right, height], "colour": "#506482"}]
    assert background.getpixel(((left + right) // 2, 45 * scale)) == (80, 100, 130)
    assert background.getpixel(((main_left + main_right) // 2, height // 2)) == (240, 242, 245)


@pytest.mark.parametrize("scale", [1, 2])
def test_equal_side_surfaces_leave_valid_sampling_room(scale):
    canvas = Image.new("RGB", (400 * scale, 240 * scale), (240, 242, 245))
    canvas.paste((80, 100, 130), (0, 0, canvas.width // 2, canvas.height))

    background, finding = margins_background.background(canvas)

    assert background.tobytes() == canvas.tobytes()
    assert len(finding["side_surfaces"]) == 1


@pytest.mark.parametrize("scale", [1, 2])
def test_large_inset_chart_panel_does_not_become_a_side_surface(scale):
    canvas = Image.new("RGB", (400 * scale, 240 * scale), (240, 242, 245))
    ImageDraw.Draw(canvas).rectangle((10 * scale, 10 * scale, 390 * scale - 1, 230 * scale - 1), fill="white")

    background, finding = margins_background.background(canvas)

    assert "side_surfaces" not in finding
    assert background.getcolors() == [(canvas.width * canvas.height, (240, 242, 245))]
