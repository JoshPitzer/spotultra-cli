from PIL import Image, ImageChops, ImageDraw

from .constants import TRANSPARENT, Box


def render(canvas: Image.Image, regions: list[Box], excludes: list[Box]) -> Image.Image:
    out = Image.new("RGBA", canvas.size, TRANSPARENT)
    for box in regions:
        out.paste(canvas.crop(box), box[:2])
    for box in excludes:
        out.paste(TRANSPARENT, box)
    return out


def text_layout(canvas: Image.Image, rooms: dict[str, dict]) -> Image.Image:
    out = canvas.convert("RGBA")
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    stroke, scale = max(1, min(canvas.size) // 500), max(1, round(min(canvas.size) / 600))
    for role, room in rooms.items():
        left, top, right, bottom = room["box"]
        fit = room.get("fit", {})
        short = fit.get("line_height", 0) > bottom - top
        colour = (200, 45, 65) if short else (0, 160, 220)
        draw.rectangle(
            (left, top, right - 1, bottom - 1),
            fill=(*colour, 24),
            outline=(*colour, 255),
            width=min(stroke, right - left, bottom - top),
        )
        left, top, right, bottom = room["element"]
        draw.rectangle((left, top, right - 1, bottom - 1), outline=(255, 140, 0, 255), width=min(stroke, right - left, bottom - top))
        caption = f"{role} {fit['font_size']} ({fit['line_height']}px line)" if fit else str(role)
        label = _text_layout_label(caption, scale)
        x = max(0, min(room["box"][0], canvas.width - label.width))
        y = max(0, min(room["box"][1] - label.height, canvas.height - label.height))
        overlay.alpha_composite(label, (x, y))
    return Image.alpha_composite(out, overlay)


def _text_layout_label(text: str, scale: int) -> Image.Image:
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    left, top, right, bottom = probe.textbbox((0, 0), text)
    label = Image.new("RGBA", (right - left + 4, bottom - top + 4), (0, 35, 50, 230))
    ImageDraw.Draw(label).text((2 - left, 2 - top), text, fill=(255, 255, 255, 255))
    return label.resize((label.width * scale, label.height * scale), Image.Resampling.NEAREST)


def figure_parts(canvas: Image.Image, cards: list[dict]) -> Image.Image:
    image = canvas.convert("RGBA")
    draw = ImageDraw.Draw(image)
    for index, card in enumerate(cards, 1):
        for part in card["parts"]:
            left, top, right, bottom = part["box"]
            color = "orange" if not part["assignment"] else "red" if part["assignment"] == "unsupported" else "deepskyblue"
            draw.rectangle((left, top, right - 1, bottom - 1), outline=color)
            label = _text_layout_label(f"{index}.{part['short_id']}", 1)
            image.alpha_composite(label, (left, max(0, top - label.height)))
    return image


def inspect_layer(canvas: Image.Image, image: Image.Image, regions: list[Box], excludes: list[Box]) -> dict:
    expected = Image.new("L", canvas.size, 0)
    draw = ImageDraw.Draw(expected)
    for boxes, fill in ((regions, 255), (excludes, 0)):
        for left, top, right, bottom in boxes:
            draw.rectangle((left, top, right - 1, bottom - 1), fill=fill)
    size_matches, mode_matches = image.size == canvas.size, image.mode == "RGBA"
    alpha = image.getchannel("A") if mode_matches else None
    result = {
        "size": list(image.size),
        "canvas_size": list(canvas.size),
        "mode": image.mode,
        "size_matches": size_matches,
        "mode_matches": mode_matches,
        "matches_geometry": None,
        "matches_source_pixels": None,
        "matches": False,
        "expected_opaque_pixels": expected.histogram()[255],
        "actual_opaque_pixels": alpha.histogram()[255] if alpha is not None else None,
        "missing_pixels": None,
        "unexpected_pixels": None,
        "changed_source_pixels": None,
        "mismatch_box": None,
        "issues": [name for valid, name in ((size_matches, "unexpected-size"), (mode_matches, "unexpected-mode")) if not valid],
    }
    if not size_matches or not mode_matches:
        return result
    missing = ImageChops.multiply(expected, alpha.point(lambda value: 255 if value != 255 else 0))
    unexpected = ImageChops.multiply(ImageChops.invert(expected), alpha.point(lambda value: 255 if value else 0))
    red, green, blue = ImageChops.difference(canvas.convert("RGB"), image.convert("RGB")).split()
    changed = ImageChops.multiply(expected, ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda value: 255 if value else 0))
    result.update(
        missing_pixels=missing.histogram()[255],
        unexpected_pixels=unexpected.histogram()[255],
        changed_source_pixels=changed.histogram()[255],
    )
    result["matches_geometry"] = result["missing_pixels"] == result["unexpected_pixels"] == 0
    result["matches_source_pixels"] = result["changed_source_pixels"] == 0
    result["matches"] = result["matches_geometry"] and result["matches_source_pixels"]
    bounds = ImageChops.lighter(ImageChops.lighter(missing, unexpected), changed).getbbox()
    result["mismatch_box"] = list(bounds) if bounds else None
    return result
