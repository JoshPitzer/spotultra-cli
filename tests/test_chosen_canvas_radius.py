import pytest
from PIL import Image

from spotultra import config, datafiles
from spotultra.core.design.framing import rounding as framing_rounding
from spotultra.errors import ProjectError


@pytest.mark.parametrize("size,radius", [((50, 30), 8), ((31, 31), 15), ((10, 20), 5), ((1, 1), 0)])
@pytest.mark.parametrize("matte,rgb", [("#FFFFFF", (255, 255, 255)), ("#204060", (32, 64, 96))])
def test_chosen_canvas_radius_mattes_only_pixels_outside_native_rounding(size, radius, matte, rgb, monkeypatch):
    monkeypatch.setitem(config.data(*datafiles.DESIGN_FRAMING), "matte", matte)
    width, height = size
    source = Image.new("RGB", (width + 20, height + 20))
    for y in range(source.height):
        for x in range(source.width):
            source.putpixel((x, y), (x % 255, y % 255, (x + y) % 255))
    before = source.tobytes()
    canvas, cleanup = framing_rounding.rounded_canvas(source, (7, 11, 7 + width, 11 + height), radius)

    assert cleanup["matte"] == matte
    assert canvas.size == size and canvas.mode == "RGB"
    assert source.tobytes() == before
    changed = 0
    for y in range(height):
        for x in range(width):
            dx = max(radius - (x + 0.5), x + 0.5 - (width - radius), 0)
            dy = max(radius - (y + 0.5), y + 0.5 - (height - radius), 0)
            outside = dx > 0 and dy > 0 and dx**2 + dy**2 > radius**2
            expected = rgb if outside else source.getpixel((x + 7, y + 11))
            assert canvas.getpixel((x, y)) == expected
            changed += outside
    assert cleanup["removed_pixels"] == changed
    assert cleanup["chosen"] and cleanup["radius"] == radius
    assert all(value == radius for value in cleanup["corners"].values())
    assert cleanup["uncertain"] == []
    assert bool(cleanup["regions"]) == bool(changed)
    assert cleanup["sample_excludes"] == [region["box"] for region in cleanup["regions"]]


@pytest.mark.parametrize("radius", [-1, 11, 1.5, "3", True, None])
def test_chosen_canvas_radius_refuses_invalid_geometry(radius):
    image = Image.new("RGB", (60, 40), "white")
    with pytest.raises(ProjectError, match="--radius"):
        framing_rounding.rounded_canvas(image, (10, 10, 50, 30), radius)


def test_zero_radius_remains_an_exact_rgb_crop():
    image = Image.new("RGB", (30, 20), (15, 30, 45))
    actual, cleanup = framing_rounding.rounded_canvas(image, (2, 3, 24, 18), 0)
    assert actual.tobytes() == image.crop((2, 3, 24, 18)).tobytes()
    assert cleanup["removed_pixels"] == 0
