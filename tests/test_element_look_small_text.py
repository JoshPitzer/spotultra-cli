import random

from PIL import Image, ImageDraw

from spotultra.core.design import elements


def _thin_text(ink, backing=(232, 232, 232), seed=7):
    noise = random.Random(seed)
    image = Image.new("RGB", (80, 40), backing)
    px = image.load()

    def blend(share, spread):
        return tuple(max(0, min(255, round(b + (i - b) * share) + noise.randint(-spread, spread))) for b, i in zip(backing, ink, strict=True))

    for x in range(26, 48):
        for y in range(12, 28):
            px[x, y] = blend(0, 7)
    for x in range(30, 44, 3):
        for y in range(16, 24):
            px[x, y] = blend(1, 3) if (x, y) in ((30, 18), (36, 20), (42, 22)) else blend(noise.uniform(0.35, 0.8), 7)
            px[x + 1, y] = blend(noise.uniform(0.1, 0.5), 7)
    return image


def test_a_tight_box_on_thin_antialiased_text_reads_the_backing_and_the_full_ink():
    found = elements.look(_thin_text((0, 0, 0)), (30, 16, 44, 24))
    assert found["fill"] == found["around"]
    assert all(abs(channel - 232) <= 7 for channel in bytes.fromhex(found["fill"][1:]))
    assert all(channel <= 12 for channel in bytes.fromhex(found["ink"][1:]))


def test_thin_coloured_text_keeps_its_hue():
    red, green, blue = bytes.fromhex(elements.look(_thin_text((200, 0, 40)), (30, 16, 44, 24))["ink"][1:])
    assert red >= 188 and green <= 12 and blue <= 52


def test_a_surface_of_its_own_and_solid_ink_are_unchanged():
    image = Image.new("RGB", (120, 60), "#202840")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 10, 99, 49), fill="#FFFFFF")
    draw.rectangle((40, 24, 79, 35), fill="#808080")
    draw.point((45, 20), fill="#000000")
    assert elements.look(image, (20, 10, 100, 50)) == {"fill": "#FFFFFF", "around": "#202840", "ink": "#808080"}
