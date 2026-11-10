from PIL import Image, ImageDraw

from spotultra.core.design import rendering


def test_transparent_layer_preserves_full_canvas_coordinates_and_selected_pixels(tmp_path):
    canvas = Image.new("RGB", (96, 64), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((17, 12, 25, 18), fill=(35, 45, 55))
    draw.rectangle((67, 43, 75, 49), fill=(80, 130, 200))
    layer = rendering.render(canvas, [(12, 8, 32, 24), (60, 38, 82, 54)], [])

    assert layer.mode == "RGBA" and layer.size == canvas.size
    assert layer.getpixel((20, 15)) == (35, 45, 55, 255)
    assert layer.getpixel((70, 46)) == (80, 130, 200, 255)
    assert layer.getpixel((13, 9)) == (255, 255, 255, 255)
    assert layer.getpixel((0, 0)) == (255, 255, 255, 0)
    assert layer.getpixel((32, 15))[3] == 0
    assert layer.getpixel((20, 24))[3] == 0
    assert layer.getpixel((50, 32))[3] == 0

    path = tmp_path / "layer.png"
    layer.save(path, "PNG")
    with Image.open(path) as saved:
        assert saved.format == "PNG" and saved.mode == "RGBA" and saved.size == canvas.size
        assert saved.tobytes() == layer.tobytes()


def test_exclusions_clear_overlapping_regions_and_leave_opaque_card_fills():
    canvas = Image.new("RGB", (80, 60), (247, 248, 252))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((22, 20, 35, 29), fill=(10, 20, 30))
    layer = rendering.render(canvas, [(10, 10, 45, 40), (30, 15, 65, 50)], [(24, 18, 39, 32)])

    assert layer.getpixel((23, 23)) == (10, 20, 30, 255)
    assert layer.getpixel((25, 23)) == (255, 255, 255, 0)
    assert layer.getpixel((35, 23)) == (255, 255, 255, 0)
    assert layer.getpixel((24, 18))[3] == 0
    assert layer.getpixel((38, 31))[3] == 0
    assert layer.getpixel((39, 31))[3] == 255
    assert layer.getpixel((38, 32))[3] == 255
    assert layer.getpixel((40, 23)) == (247, 248, 252, 255)
    assert layer.getpixel((60, 45)) == (247, 248, 252, 255)
    assert layer.getpixel((70, 45))[3] == 0


def test_transparent_layer_composites_at_original_positions_over_any_reference():
    canvas = Image.new("RGB", (72, 48), (255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((19, 15, 25, 20), fill=(30, 40, 50))
    layer = rendering.render(canvas, [(14, 10, 34, 28)], [(27, 10, 34, 16)])
    background = Image.new("RGBA", canvas.size, (110, 80, 140, 255))
    composite = Image.alpha_composite(background, layer)

    assert composite.size == canvas.size
    assert composite.getpixel((21, 17)) == (30, 40, 50, 255)
    assert composite.getpixel((15, 11)) == (255, 255, 255, 255)
    assert composite.getpixel((0, 0)) == (110, 80, 140, 255)
    assert composite.getpixel((28, 11)) == (110, 80, 140, 255)
    assert canvas.mode == "RGB" and canvas.getpixel((21, 17)) == (30, 40, 50)


def test_empty_layer_is_full_size_and_fully_transparent():
    canvas = Image.new("RGB", (60, 40), (20, 30, 40))
    layer = rendering.render(canvas, [], [])

    assert layer.mode == "RGBA" and layer.size == canvas.size
    assert layer.getchannel("A").getbbox() is None
