import hashlib

import pytest
from PIL import Image, ImageDraw

from spotultra import config, datafiles
from spotultra.core.design.framing import loading as framing_loading
from spotultra.errors import ProjectError


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize("hidden", [(0, 0, 0), (20, 80, 220), (255, 30, 100)])
def test_transparent_rgb_values_do_not_change_visible_input(hidden, tmp_path):
    image = Image.new("RGBA", (4, 2), (*hidden, 0))
    image.putpixel((1, 0), (230, 70, 20, 255))
    image.putpixel((2, 0), (0, 0, 0, 255))
    image.putpixel((3, 0), (10, 30, 50, 128))
    path = tmp_path / "alpha.png"
    image.save(path)
    before = _hash(path)

    loaded = framing_loading.load(path)

    assert loaded.mode == "RGB" and loaded.size == image.size
    assert list(loaded.getdata()) == [(255, 255, 255), (230, 70, 20), (0, 0, 0), (132, 142, 152), *[(255, 255, 255)] * 4]
    normalization = dict(loaded.info["input_normalization"])
    assert set(normalization.pop("alpha_corners")) == {"top_left", "top_right", "bottom_left", "bottom_right"}
    assert normalization == {
        "encoded_size": [4, 2],
        "encoded_mode": "RGBA",
        "exif_orientation": None,
        "orientation_applied": False,
        "alpha_composited": True,
        "alpha_matte": "#FFFFFF",
    }
    assert _hash(path) == before


def test_luminance_alpha_uses_the_same_reference_matte(tmp_path):
    image = Image.new("LA", (3, 1))
    image.putdata([(0, 0), (50, 128), (90, 255)])
    path = tmp_path / "alpha-gray.png"
    image.save(path)

    loaded = framing_loading.load(path)

    assert list(loaded.getdata()) == [(255, 255, 255), (152, 152, 152), (90, 90, 90)]
    assert loaded.info["input_normalization"]["encoded_mode"] == "LA"
    assert loaded.info["input_normalization"]["alpha_composited"] is True


def test_palette_alpha_is_composited_and_not_carried_into_rgb_output(tmp_path):
    image = Image.new("P", (3, 1))
    palette = [0] * 768
    palette[:9] = [20, 80, 220, 10, 30, 50, 210, 30, 90]
    image.putpalette(palette)
    image.putdata([0, 1, 2])
    path = tmp_path / "palette.png"
    image.save(path, transparency=bytes([0, 128, 255]))

    loaded = framing_loading.load(path)

    assert list(loaded.getdata()) == [(255, 255, 255), (132, 142, 152), (210, 30, 90)]
    assert "transparency" not in loaded.info
    destination = tmp_path / "normalized.png"
    loaded.save(destination)
    with Image.open(destination) as normalized:
        assert normalized.mode == "RGB" and "transparency" not in normalized.info
        assert normalized.convert("RGB").tobytes() == loaded.tobytes()


def test_rgb_transparent_colour_key_is_respected(tmp_path):
    image = Image.new("RGB", (2, 1), (1, 2, 3))
    image.putpixel((1, 0), (30, 60, 90))
    path = tmp_path / "colour-key.png"
    image.save(path, transparency=(1, 2, 3))

    loaded = framing_loading.load(path)

    assert list(loaded.getdata()) == [(255, 255, 255), (30, 60, 90)]
    assert "transparency" not in loaded.info


@pytest.mark.parametrize(
    "mode,value,expected,extension",
    [
        ("RGB", (20, 30, 40), (20, 30, 40), "png"),
        ("RGBA", (20, 30, 40, 255), (20, 30, 40), "png"),
        ("L", 71, (71, 71, 71), "png"),
        ("CMYK", (0, 255, 255, 0), (255, 0, 0), "tiff"),
    ],
)
def test_opaque_input_pixels_keep_their_existing_rgb_interpretation(mode, value, expected, extension, tmp_path):
    image = Image.new(mode, (9, 6), value)
    path = tmp_path / f"opaque.{extension}"
    image.save(path)
    before = _hash(path)

    loaded = framing_loading.load(path)

    assert loaded.mode == "RGB" and loaded.size == (9, 6)
    assert set(loaded.getdata()) == {expected}
    normalization = loaded.info["input_normalization"]
    assert normalization["encoded_mode"] == mode
    assert normalization["alpha_composited"] is False and normalization["alpha_matte"] is None
    assert normalization["orientation_applied"] is False
    assert _hash(path) == before


@pytest.mark.parametrize(
    "orientation,order",
    [(1, "RGBY"), (2, "GRYB"), (3, "YBGR"), (4, "BYRG"), (5, "RBGY"), (6, "BRYG"), (7, "YGBR"), (8, "GYRB")],
)
def test_exif_display_orientation_is_applied_before_coordinates_are_measured(orientation, order, tmp_path):
    colours = {"R": (240, 20, 20), "G": (20, 240, 20), "B": (20, 20, 240), "Y": (240, 240, 20)}
    image = Image.new("RGB", (200, 120))
    draw = ImageDraw.Draw(image)
    for box, colour in zip(((0, 0, 99, 59), (100, 0, 199, 59), (0, 60, 99, 119), (100, 60, 199, 119)), "RGBY", strict=True):
        draw.rectangle(box, fill=colours[colour])
    exif = Image.Exif()
    exif[274] = orientation
    path = tmp_path / "oriented.jpg"
    image.save(path, quality=100, subsampling=0, exif=exif)
    before = _hash(path)

    loaded = framing_loading.load(path)

    assert loaded.size == ((120, 200) if orientation >= 5 else (200, 120))
    points = [
        (loaded.width // 4, loaded.height // 4),
        (3 * loaded.width // 4, loaded.height // 4),
        (loaded.width // 4, 3 * loaded.height // 4),
        (3 * loaded.width // 4, 3 * loaded.height // 4),
    ]
    for point, colour in zip(points, order, strict=True):
        assert max(abs(a - b) for a, b in zip(loaded.getpixel(point), colours[colour], strict=True)) <= 3
    normalization = loaded.info["input_normalization"]
    assert normalization["encoded_size"] == [200, 120]
    assert normalization["encoded_mode"] == "RGB" and normalization["exif_orientation"] == orientation
    assert normalization["orientation_applied"] == (orientation != 1)
    assert loaded.getexif().get(274) == (1 if orientation == 1 else None)
    assert _hash(path) == before
    destination = tmp_path / "canvas.png"
    loaded.save(destination)
    with Image.open(destination) as saved:
        assert saved.size == loaded.size and saved.convert("RGB").tobytes() == loaded.tobytes()


@pytest.mark.parametrize("orientation", ["6", b"6", (6, 8), [6], True])
def test_malformed_orientation_is_ignored_without_leaking_non_json_metadata(orientation, tmp_path, monkeypatch):
    path = tmp_path / "malformed.png"
    Image.new("RGB", (12, 8), (20, 30, 40)).save(path)
    before = _hash(path)
    original_open = Image.open

    def malformed_open(*args, **kwargs):
        image = original_open(*args, **kwargs)
        image.getexif()[274] = orientation
        return image

    monkeypatch.setattr(Image, "open", malformed_open)
    loaded = framing_loading.load(path)
    assert loaded.size == (12, 8) and set(loaded.getdata()) == {(20, 30, 40)}
    assert loaded.info["input_normalization"]["exif_orientation"] is None
    assert loaded.info["input_normalization"]["orientation_applied"] is False
    assert loaded.getexif().get(274) is None
    assert _hash(path) == before


@pytest.mark.parametrize("contents", [None, b"this is not an image"])
def test_unreadable_input_keeps_a_path_specific_product_error(contents, tmp_path):
    path = tmp_path / "broken.png"
    if contents is not None:
        path.write_bytes(contents)
    with pytest.raises(ProjectError, match=r"broken\.png: (not an image Pillow can read|the stored image is missing)"):
        framing_loading.load(path)


def test_configured_matte_controls_transparent_and_blended_pixels(tmp_path, monkeypatch):
    monkeypatch.setitem(config.data(*datafiles.DESIGN_FRAMING), "matte", "#204060")
    image = Image.new("RGBA", (3, 1))
    image.putdata([(200, 160, 120, alpha) for alpha in (0, 128, 255)])
    path = tmp_path / "configured.png"
    image.save(path)

    loaded = framing_loading.load(path)

    assert list(loaded.getdata()) == [(32, 64, 96), (116, 112, 108), (200, 160, 120)]
    assert loaded.info["input_normalization"]["alpha_matte"] == "#204060"
