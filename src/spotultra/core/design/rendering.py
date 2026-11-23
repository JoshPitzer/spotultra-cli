from PIL import Image, ImageChops, ImageDraw

from ... import config
from .constants import TRANSPARENT, Box, records, rendering_data

FIGURES_PATH = ("report", "figures.yaml")


def render(canvas: Image.Image, regions: list[Box], excludes: list[Box]) -> Image.Image:
    out = Image.new("RGBA", canvas.size, TRANSPARENT)
    for box in regions:
        out.paste(canvas.crop(box), box[:2])
    for box in excludes:
        out.paste(TRANSPARENT, box)
    return out


def text_layout(canvas: Image.Image, rooms: dict[str, dict]) -> Image.Image:
    look = rendering_data()["text_layout"]
    keys, fit_keys = records()["text_room"], records()["text_fit"]
    out = canvas.convert("RGBA")
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    stroke, scale = max(1, min(canvas.size) // look["stroke_divisor"]), max(1, round(min(canvas.size) / look["scale_divisor"]))
    for role, room in rooms.items():
        left, top, right, bottom = room[keys["box"]]
        fit = room.get(keys["fit"], {})
        short = fit.get(fit_keys["line_height"], 0) > bottom - top
        colour = tuple(look["short_room"]) if short else tuple(look["room"])
        draw.rectangle(
            (left, top, right - 1, bottom - 1),
            fill=(*colour, look["room_alpha"]),
            outline=(*colour, 255),
            width=min(stroke, right - left, bottom - top),
        )
        left, top, right, bottom = room[keys["element"]]
        draw.rectangle((left, top, right - 1, bottom - 1), outline=tuple(look["element"]), width=min(stroke, right - left, bottom - top))
        caption = look["caption"].format(role=role, font_size=fit[fit_keys["font_size"]], line_height=fit[fit_keys["line_height"]]) if fit else str(role)
        label = _text_layout_label(caption, scale)
        x = max(0, min(room[keys["box"]][0], canvas.width - label.width))
        y = max(0, min(room[keys["box"]][1] - label.height, canvas.height - label.height))
        overlay.alpha_composite(label, (x, y))
    return Image.alpha_composite(out, overlay)


def _text_layout_label(text: str, scale: int) -> Image.Image:
    look = rendering_data()["label"]
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    left, top, right, bottom = probe.textbbox((0, 0), text)
    pad, offset = look["size_pad"], look["text_offset"]
    label = Image.new("RGBA", (right - left + pad, bottom - top + pad), tuple(look["background"]))
    ImageDraw.Draw(label).text((offset - left, offset - top), text, fill=tuple(look["text"]))
    return label.resize((label.width * scale, label.height * scale), Image.Resampling.NEAREST)


def figure_parts(canvas: Image.Image, cards: list[dict]) -> Image.Image:
    look = rendering_data()["figure_parts"]
    held = records()
    element, keys, unsupported = held["element"], held["figure_part"], config.data(*FIGURES_PATH)["roles"]["unsupported"]
    image = canvas.convert("RGBA")
    draw = ImageDraw.Draw(image)
    for index, card in enumerate(cards, 1):
        for part in card[element["parts"]]:
            left, top, right, bottom = part[element["box"]]
            color = look["unassigned"] if not part[keys["assignment"]] else look["unsupported"] if part[keys["assignment"]] == unsupported else look["assigned"]
            draw.rectangle((left, top, right - 1, bottom - 1), outline=color)
            label = _text_layout_label(look["caption"].format(index=index, short_id=part[keys["short_id"]]), 1)
            image.alpha_composite(label, (left, max(0, top - label.height)))
    return image


def inspect_layer(canvas: Image.Image, image: Image.Image, regions: list[Box], excludes: list[Box]) -> dict:
    expected = Image.new("L", canvas.size, 0)
    draw = ImageDraw.Draw(expected)
    for boxes, fill in ((regions, 255), (excludes, 0)):
        for left, top, right, bottom in boxes:
            draw.rectangle((left, top, right - 1, bottom - 1), fill=fill)
    keys, issues = rendering_data()["inspection"], rendering_data()["issues"]
    size_matches, mode_matches = image.size == canvas.size, image.mode == "RGBA"
    alpha = image.getchannel("A") if mode_matches else None
    result = {
        keys["size"]: list(image.size),
        keys["canvas_size"]: list(canvas.size),
        keys["mode"]: image.mode,
        keys["size_matches"]: size_matches,
        keys["mode_matches"]: mode_matches,
        keys["matches_geometry"]: None,
        keys["matches_source_pixels"]: None,
        keys["matches"]: False,
        keys["expected_opaque_pixels"]: expected.histogram()[255],
        keys["actual_opaque_pixels"]: alpha.histogram()[255] if alpha is not None else None,
        keys["missing_pixels"]: None,
        keys["unexpected_pixels"]: None,
        keys["changed_source_pixels"]: None,
        keys["mismatch_box"]: None,
        keys["issues"]: [name for valid, name in ((size_matches, issues["unexpected_size"]), (mode_matches, issues["unexpected_mode"])) if not valid],
    }
    if not size_matches or not mode_matches:
        return result
    missing = ImageChops.multiply(expected, alpha.point(lambda value: 255 if value != 255 else 0))
    unexpected = ImageChops.multiply(ImageChops.invert(expected), alpha.point(lambda value: 255 if value else 0))
    red, green, blue = ImageChops.difference(canvas.convert("RGB"), image.convert("RGB")).split()
    changed = ImageChops.multiply(expected, ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda value: 255 if value else 0))
    result.update(
        {
            keys["missing_pixels"]: missing.histogram()[255],
            keys["unexpected_pixels"]: unexpected.histogram()[255],
            keys["changed_source_pixels"]: changed.histogram()[255],
        }
    )
    result[keys["matches_geometry"]] = result[keys["missing_pixels"]] == result[keys["unexpected_pixels"]] == 0
    result[keys["matches_source_pixels"]] = result[keys["changed_source_pixels"]] == 0
    result[keys["matches"]] = result[keys["matches_geometry"]] and result[keys["matches_source_pixels"]]
    bounds = ImageChops.lighter(ImageChops.lighter(missing, unexpected), changed).getbbox()
    result[keys["mismatch_box"]] = list(bounds) if bounds else None
    return result
