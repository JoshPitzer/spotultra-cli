import math
import re

from .... import config
from .. import theme as theming
from . import scalars

MESSAGES_PATH = ("messages", "core", "report.yaml")
FONT_FALLBACKS = ("serif", "sans-serif", "monospace", "system-ui", "cursive", "fantasy")
FONT_WEIGHTS = ("normal", "bold", "lighter", "bolder", *(str(weight) for weight in range(100, 1000, 100)))
TEXT_ALIGNMENTS = ("left", "center", "right")
TEXT_SIZE = re.compile(r"^(\d+(?:\.\d+)?)(pt|px)$")
TEXT_STYLE_KEYS = ("fontFamily", "fontSize", "fontStyle", "fontWeight", "color", "textDecoration", "transform", "character_spacing", "alignment")
TYPOGRAPHY_KEYS = ("fontFamily", "fontSize", "fontWeight", "transform", "character_spacing")
TRANSFORMS = ("none", "upper", "lower")
TEXT_RUNS = ("page_title", "page_subtitle", "company", "heading", "lead", "body")


def text_run_problems(run: object, require_typography: bool = False) -> list[str]:
    if not isinstance(run, dict):
        return ["` must be a mapping of text style"]
    out = [f".{key}` is not a supported text style" for key in run if key not in TEXT_STYLE_KEYS]
    if require_typography:
        out += [f".{key}` is required" for key in TYPOGRAPHY_KEYS if key not in run]
    for key, value in run.items():
        if not require_typography and isinstance(value, str) and theming.SLOT.fullmatch(value):
            continue
        if key == "fontSize":
            size = TEXT_SIZE.fullmatch(value) if isinstance(value, str) else None
            if not size or not math.isfinite(float(size[1])) or float(size[1]) <= 0 or (require_typography and size[2] != "pt"):
                out.append(f".{key}` must be a positive size in {'points (for example 18pt)' if require_typography else 'pt or px'}")
        elif key == "fontFamily":
            if not isinstance(value, str) or not value.strip() or (require_typography and "{{" in value):
                out.append(f".{key}` must name a font family")
            elif require_typography:
                families = [family.strip() for family in value.split(",")]
                if not all(families) or families[-1].lower() not in FONT_FALLBACKS:
                    out.append(config.data(*MESSAGES_PATH)["template"]["font_stack"].format(key=key, fallbacks=config.listed(FONT_FALLBACKS)))
        elif key == "alignment" and value not in TEXT_ALIGNMENTS:
            out.append(config.data(*MESSAGES_PATH)["template"]["alignment"].format(key=key, alignments=config.listed(TEXT_ALIGNMENTS)))
        elif key == "fontWeight" and value not in FONT_WEIGHTS:
            out.append(config.data(*MESSAGES_PATH)["template"]["font_weight"].format(key=key))
        elif key == "fontStyle" and value not in ("normal", "italic", "oblique"):
            out.append(config.data(*MESSAGES_PATH)["template"]["font_style"].format(key=key))
        elif key == "transform" and value not in TRANSFORMS:
            out.append(config.data(*MESSAGES_PATH)["template"]["transform"].format(key=key, transforms=config.listed(TRANSFORMS)))
        elif key == "character_spacing" and (not isinstance(value, str) or any(char not in " \u2009\u200a" for char in value)):
            out.append(config.data(*MESSAGES_PATH)["template"]["spacing"].format(key=key))
        elif key == "color" and not scalars.colour(value):
            out.append(f".{key}` must be a colour or a slot")
        elif key == "textDecoration" and value not in ("none", "underline", "overline", "line-through"):
            out.append(config.data(*MESSAGES_PATH)["template"]["decoration"].format(key=key))
    return out
