import math
import re
from functools import lru_cache

from PIL import ImageFont

from . import pbir

TEXTBOX_LINE_HEIGHT_EM = 1.35
TEXTBOX_PARAGRAPH_FONT_PX = 12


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
    face = " ".join(word for enabled, word in ((weight == "bold", "Bold"), (variant == "italic", "Italic")) if enabled)
    for family in families.split(","):
        name = family.strip().strip("'\"")
        if not name or any(char in name for char in ("/", "\\", ":", "\x00")):
            continue
        for candidate in dict.fromkeys(f"{base} {face}".strip() for base in (name, name.title())):
            try:
                return ImageFont.truetype(candidate, size)
            except OSError:
                continue
    return None


def text_width(text: str, style: dict, fit: dict) -> float:
    pixels = pbir.points(style["fontSize"]) * fit["pt_px"]
    font = _text_font(style.get("fontFamily", ""), style.get("fontWeight", "normal"), style.get("fontStyle", "normal"), max(1, round(pixels)))
    return font.getlength(text) if font else len(text) * pixels * fit["label_char"]


def wrapped_lines(text: str, style: dict, width: int, fit: dict) -> int:
    lines = 0
    for paragraph in text.split("\n"):
        lines += 1
        current = ""
        for word in re.findall(r"\s*\S+", paragraph):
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
