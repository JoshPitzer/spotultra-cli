import hashlib

from PIL import Image, ImageOps

from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.design import constants


def test_raw_ruler_and_canvas_share_display_oriented_coordinates(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    source = Image.new("RGB", (200, 120), "white")
    source.paste((220, 30, 60), (0, 0, 60, 40))
    exif = Image.Exif()
    exif[274] = 6
    path = tmp_path / "oriented.jpg"
    source.save(path, exif=exif, quality=95)
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    identity = example.run(None, None, str(path), None, None)["example"]
    measured = example.run(identity, "measure", None, None, None)
    assert measured["size"] == [120, 200]
    normalization = measured["input_normalization"]
    assert normalization["encoded_size"] == [200, 120] and normalization["orientation_applied"] is True
    assert normalization["exif_orientation"] == 6
    result = example.run(identity, "canvas", None, "0,0,120,200", None)
    stage = catalog_examples.example_stage(catalog_root, identity)
    entry = example_staging.manifest(stage)["targets"]["canvas-content"]
    assert result["raw_size"] == [120, 200] and entry["input_normalization"] == normalization
    with Image.open(path) as encoded, Image.open(stage / constants.CANVAS_FILE) as canvas:
        expected = ImageOps.exif_transpose(encoded).convert("RGB")
        assert canvas.size == expected.size and canvas.tobytes() == expected.tobytes()
    raw = catalog_examples.example_raw(catalog_root, catalog_examples.examples(catalog_root)[0])
    assert hashlib.sha256(raw.read_bytes()).hexdigest() == original
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original


def test_transparent_input_canvas_uses_visible_pixels_and_records_the_matte(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    source = Image.new("RGBA", (32, 24), (5, 200, 30, 0))
    source.paste((210, 20, 60, 255), (5, 5, 15, 15))
    path = tmp_path / "transparent.png"
    source.save(path)
    identity = example.run(None, None, str(path), None, None)["example"]
    result = example.run(identity, "canvas", None, "0,0,32,24", None)
    assert result["input_normalization"]["alpha_composited"] is True
    assert result["input_normalization"]["alpha_matte"] == "#FFFFFF"
    stage = catalog_examples.example_stage(catalog_root, identity)
    with Image.open(stage / constants.CANVAS_FILE) as canvas:
        assert canvas.mode == "RGB" and canvas.size == source.size
        assert canvas.getpixel((0, 0)) == (255, 255, 255)
        assert canvas.getpixel((7, 7)) == (210, 20, 60)
