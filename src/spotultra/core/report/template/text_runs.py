import math
import re

from .... import config, datafiles
from .. import theme as theming
from . import scalars


def _keys(group: str) -> tuple[str, ...]:
    schema, style = config.data(*datafiles.REPORT_THEME), config.data(*datafiles.FORMATS_PBIR)["text_style"]
    keys, settings = schema[group], schema["text_run_settings"]
    return (*(style[name] for name in keys["styles"]), *(settings[name] for name in keys["settings"]))


def _weights() -> tuple[str, ...]:
    named, numbers = config.data(*datafiles.FORMATS_PBIR)["text_style_values"], config.data(*datafiles.REPORT_TEMPLATE)["font_weight_numbers"]
    return (
        named["normal"],
        named["bold"],
        named["lighter"],
        named["bolder"],
        *(str(weight) for weight in range(numbers["start"], numbers["stop"], numbers["step"])),
    )


FONT_FALLBACKS = tuple(config.data(*datafiles.REPORT_TEMPLATE)["font_fallbacks"])
FONT_WEIGHTS = _weights()
TEXT_ALIGNMENTS = tuple(config.data(*datafiles.FORMATS_PBIR)["alignment_values"].values())
TEXT_SIZE = re.compile(config.data(*datafiles.REPORT_TEMPLATE)["patterns"]["text_size"])
TEXT_STYLE_KEYS = _keys("text_run_keys")
TYPOGRAPHY_KEYS = _keys("typography_keys")
TRANSFORMS = tuple(config.data(*datafiles.REPORT_PBIR)["text"]["transforms"].values())
TEXT_RUNS = tuple(config.data(*datafiles.REPORT_THEME)["text_run_names"])


def text_run_problems(run: object, require_typography: bool = False) -> list[str]:
    texts = config.data(*datafiles.MESSAGES_CORE_REPORT)["template"]
    if not isinstance(run, dict):
        return [texts["run_mapping"]]
    out = [texts["run_key"].format(key=key) for key in run if key not in TEXT_STYLE_KEYS]
    if require_typography:
        out += [texts["run_required"].format(key=key) for key in TYPOGRAPHY_KEYS if key not in run]
    named, spacings = config.data(*datafiles.FORMATS_PBIR)["text_style_values"], tuple(config.data(*datafiles.REPORT_TEMPLATE)["character_spacings"].values())
    points, slot_open = config.data(*datafiles.REPORT_PBIR)["sizes"]["points"], config.data(*datafiles.REPORT_THEME)["slots"]["open"]
    style, settings = config.data(*datafiles.FORMATS_PBIR)["text_style"], config.data(*datafiles.REPORT_THEME)["text_run_settings"]
    for key, value in run.items():
        if not require_typography and isinstance(value, str) and theming.SLOT.fullmatch(value):
            continue
        if key == style["font_size"]:
            size = TEXT_SIZE.fullmatch(value) if isinstance(value, str) else None
            if not size or not math.isfinite(float(size[1])) or float(size[1]) <= 0 or (require_typography and size[2] != points):
                out.append(texts["run_size_points" if require_typography else "run_size"].format(key=key))
        elif key == style["font_family"]:
            if not isinstance(value, str) or not value.strip() or (require_typography and slot_open in value):
                out.append(texts["run_family"].format(key=key))
            elif require_typography:
                families = [family.strip() for family in value.split(config.data(*datafiles.REPORT_TEXT)["fonts"]["family_separator"])]
                if not all(families) or families[-1].lower() not in FONT_FALLBACKS:
                    out.append(texts["font_stack"].format(key=key, fallbacks=config.listed(FONT_FALLBACKS)))
        elif key == settings["alignment"] and value not in TEXT_ALIGNMENTS:
            out.append(texts["alignment"].format(key=key, alignments=config.listed(TEXT_ALIGNMENTS)))
        elif key == style["font_weight"] and value not in FONT_WEIGHTS:
            out.append(texts["font_weight"].format(key=key))
        elif key == style["font_style"] and value not in (named["normal"], *named["slanted"]):
            out.append(texts["font_style"].format(key=key))
        elif key == settings["transform"] and value not in TRANSFORMS:
            out.append(texts["transform"].format(key=key, transforms=config.listed(TRANSFORMS)))
        elif key == settings["character_spacing"] and (not isinstance(value, str) or any(char not in spacings for char in value)):
            out.append(texts["spacing"].format(key=key))
        elif key == style["color"] and not scalars.colour(value):
            out.append(texts["run_colour"].format(key=key))
        elif key == style["text_decoration"] and value not in (named["none"], named["underline"], named["overline"], named["line_through"]):
            out.append(texts["decoration"].format(key=key))
    return out
