import pytest
from PIL import Image, ImageDraw

from spotultra.core.design import backing, measure


def _canvas():
    image = Image.new("RGB", (400, 300), "#202840")
    back = image.copy()
    draw = ImageDraw.Draw(image)
    draw.rectangle((40, 40, 359, 259), fill="#FFFFFF")
    draw.rectangle((60, 60, 159, 71), fill="#101010")
    draw.rectangle((60, 120, 299, 219), fill="#3080C0")
    return image, back


def test_a_box_on_an_unestimated_panel_reports_blocks_against_the_panel_colour():
    image, back = _canvas()
    found = measure.region(image, back, (44, 44, 356, 256))
    assert found["content_blocks"] == [[44, 44, 356, 256]]
    assert found["surface"]["colour"] == "#FFFFFF"
    assert found["surface"]["content_reference"] == "dominant-colour"
    assert found["surface"]["content_blocks"] == [[60, 120, 300, 220], [60, 60, 160, 72]]
    assert found["surface"]["content_box"] == [60, 60, 300, 220]


def test_a_box_on_the_estimated_background_reports_no_surface():
    image, back = _canvas()
    found = measure.region(image, back, (0, 0, 400, 300))
    assert "surface" not in found
    assert found["content_blocks"] == [[40, 40, 360, 260]]


def test_no_surface_is_reported_before_a_background_exists():
    image, _ = _canvas()
    assert "surface" not in measure.region(image, None, (44, 44, 356, 256))


def test_a_surface_profile_follows_the_requested_axis():
    image, back = _canvas()
    found = measure.region(image, back, (50, 50, 350, 110), profile_axis="rows")
    assert {"rows": [60, 72], "from": 60, "to": 160} in found["surface"]["content_profile"]


def _gradient_card(noise=0):
    image = Image.new("RGB", (400, 300), "#202840")
    back = image.copy()
    px = image.load()
    for y in range(40, 260):
        for x in range(40, 360):
            wobble = ((x * 7 + y * 13) % (2 * noise + 1)) - noise if noise else 0
            px[x, y] = (60 + (x - 40) // 4 + wobble, 40 + (y - 40) // 5 + wobble, 180 + (x - 40) // 8 + wobble)
    draw = ImageDraw.Draw(image)
    draw.rectangle((60, 60, 199, 75), fill="#F0EDFA")
    draw.rectangle((60, 100, 129, 139), fill="#FFFFFF")
    return image, back


@pytest.mark.parametrize("noise", [0, 3])
def test_a_gradient_card_is_measured_against_its_fitted_linear_gradient(noise):
    image, back = _gradient_card(noise)
    found = measure.region(image, back, (44, 44, 356, 256))
    assert found["content_blocks"] == [[44, 44, 356, 256]]
    held = found["surface"]
    assert held["content_reference"] == "linear-gradient"
    assert held["content_blocks"] == [[60, 100, 130, 140], [60, 60, 200, 76]]
    red, green, blue = bytes.fromhex(held["corners"]["top_left"][1:])
    assert abs(red - 61) <= 3 and abs(green - 40) <= 3 and abs(blue - 180) <= 3
    red, green, blue = bytes.fromhex(held["corners"]["bottom_right"][1:])
    assert abs(red - 138) <= 3 and abs(green - 82) <= 3 and abs(blue - 219) <= 3


def test_an_inexact_background_estimate_still_yields_the_blocks_on_a_gradient_bar():
    image = Image.new("RGB", (600, 40))
    back = Image.new("RGB", (600, 40))
    for x in range(600):
        for y in range(40):
            image.putpixel((x, y), (60 + x // 6, 30 + x // 20, 120 + x // 12))
            back.putpixel((x, y), (60 + x // 6 + (14 if 150 < x < 450 else 0), 30 + x // 20, 120 + x // 12))
    draw = ImageDraw.Draw(image)
    draw.rectangle((100, 12, 199, 27), fill="#F6F4F9")
    draw.rectangle((320, 12, 399, 27), fill="#F6F4F9")
    found = measure.region(image, back, (0, 0, 600, 40))
    assert found["content_block_count"] == 1
    assert found["surface"]["content_blocks"] == [[100, 12, 200, 28], [320, 12, 400, 28]]


def test_the_fit_ignores_large_marks_and_reports_a_flat_backing_as_flat():
    image, _ = _canvas()
    fitted = backing.fit(image.crop((44, 44, 356, 256)))
    assert fitted["varies"] is False and fitted["colour"] == (255, 255, 255)
    assert set(fitted["corners"]) == {(255, 255, 255)}
    assert backing.fit(Image.new("RGB", (1, 1), "#123456")) is None
    assert "surface" not in measure.region(Image.new("RGB", (4, 4), "#123456"), Image.new("RGB", (4, 4), "#123456"), (0, 0, 1, 1))
