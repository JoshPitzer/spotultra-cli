import math
import re
from functools import lru_cache

from PIL import ImageFont

from ... import config
from . import pbir

VALUES_PATH = ("report", "text.yaml")
PBIR_VALUES_PATH = ("report", "pbir.yaml")
TEXTBOX_LINE_HEIGHT_EM = config.data(*VALUES_PATH)["textbox"]["line_height_em"]
TEXTBOX_PARAGRAPH_FONT_PX = config.data(*VALUES_PATH)["textbox"]["paragraph_font_px"]


def font_pixels(size: str) -> float:
    return pbir.points(size) * 96 / 72


def line_height(size: str) -> int:
    return math.ceil(max(TEXTBOX_PARAGRAPH_FONT_PX, font_pixels(size)) * TEXTBOX_LINE_HEIGHT_EM)


def line_room(top: int, bottom: int, size: str, lines: int, limit: int) -> tuple[int, int]:
    needed = max(1, lines) * line_height(size)
    if needed <= bottom - top:
        return top, bottom
    start = max(0, min((top + bottom - needed) // 2, limit - needed))
    return start, min(limit, start + needed)


@lru_cache
def _text_font(families: str, weight: str, variant: str, size: int):
    fonts, written = config.data(*VALUES_PATH)["fonts"], pbir.names()["text_style_values"]
    faces = fonts["faces"]
    styled = ((weight == written["bold"], faces["bold"]), (variant == written["italic"], faces["italic"]))
    face = fonts["face_separator"].join(word for enabled, word in styled if enabled)
    for family in families.split(fonts["family_separator"]):
        name = family.strip().strip(fonts["family_quotes"])
        if not name or any(char in name for char in ("/", "\\", ":", "\x00")):
            continue
        for candidate in dict.fromkeys(fonts["name"].format(base=base, face=face).strip() for base in (name, name.title())):
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
    return None


def text_width(text: str, style: dict, fit: dict) -> float:
    keys, normal = pbir.names()["text_style"], pbir.names()["text_style_values"]["normal"]
    pixels = pbir.points(style[keys["font_size"]]) * fit["pt_px"]
    font = _text_font(style.get(keys["font_family"], ""), style.get(keys["font_weight"], normal), style.get(keys["font_style"], normal), max(1, round(pixels)))
    return font.getlength(text) if font else len(text) * pixels * fit["label_char"]


def wrapped_lines(text: str, style: dict, width: int, fit: dict) -> int:
    lines, word_pattern = 0, config.data(*VALUES_PATH)["wrap"]["word"]
    for paragraph in text.split(config.data(*PBIR_VALUES_PATH)["paragraphs"]["line_break"]):
        lines += 1
        current = ""
        for word in re.findall(word_pattern, paragraph):
            if current and text_width(current + word, style, fit) > width:
                current = ""
                word = word.lstrip()
                lines += 1
            if text_width(word, style, fit) > width:
                for char in word:
                    if current and text_width(current + char, style, fit) > width:
                        current = ""
                        lines += 1
                    current += char
            else:
                current += word
    return lines
