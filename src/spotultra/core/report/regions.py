import math
from dataclasses import dataclass

from ... import config, datafiles
from . import slots
from .layout import Box, Frame


def _values() -> dict:
    return config.data(*datafiles.REPORT_REGIONS)


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_REPORT)["regions"]


LAYOUT_KEYS = tuple(_values()["layout_keys"])
LAYOUT_SECTIONS = tuple(_values()["layout_sections"])
CANVAS = _values()["canvas_keys"]
CANVAS_KEYS = tuple(CANVAS.values())
CANVAS_NUMBERS = tuple(key for key in CANVAS_KEYS if key != CANVAS["background"])
BACKGROUND_KEYS = tuple(_values()["background_keys"])
SCALINGS = tuple(config.data(*datafiles.FORMATS_PBIR)["image_values"]["scalings"])
CANVAS_POSITIVE = tuple(_values()["canvas_positive"])
REGION = _values()["region_names"]
REGION_NAMES = tuple(REGION.values())
BANDS = tuple(name for name in REGION_NAMES if name != REGION["body"])
CHROME = tuple(_values()["chrome"])
SIDES = tuple(_values()["sides"].values())
ITEMS = tuple(_values()["chrome_items"].values())
FLEXIBLE = tuple(_values()["chrome_items"][name] for name in _values()["flexible"])
FIGURE_STYLES = tuple(_values()["figure_styles"].values())
OVERFLOW = tuple(_values()["slicer_overflow"].values())
BODY_OVERFLOW = tuple(_values()["body_overflow"].values())
BAND = _values()["band_keys"]
BAND_KEYS = tuple(BAND.values())
REGION_FIELDS = _values()["region_fields"]
REGION_KEYS = {name: (*BAND_KEYS, *keys) if name in BANDS else tuple(keys) for name, keys in _values()["region_keys"].items()}
REGION_POSITIVE = {name: tuple(keys) for name, keys in _values()["region_positive"].items()}
BUTTON_KEYS = tuple(_values()["button_keys"])
BUDGET_KEYS = tuple(_values()["budget_keys"])
TOOLTIP_KEYS = tuple(_values()["tooltip_keys"])
TOOLTIP_POSITIVE = tuple(_values()["tooltip_positive"])
ROW_KINDS = tuple(_values()["row_kinds"])
FIT_NUMBERS = tuple(_values()["fit_numbers"])
SAMPLE_KINDS = tuple(_values()["sample_kinds"])
UNIT_KEYS = tuple(_values()["unit_keys"])
ALL_UNIT_KEYS = (*UNIT_KEYS, *_values()["unit_extra_keys"])
NONE = _values()["none"]


@dataclass(frozen=True)
class Layout:
    data: dict

    @property
    def canvas(self) -> dict:
        return self.data["canvas"]

    @property
    def body(self) -> dict:
        return self.data["regions"]["body"]

    @property
    def buttons(self) -> dict:
        return self.data["buttons"]

    @property
    def budgets(self) -> dict:
        return self.data["budgets"]

    @property
    def tooltip(self) -> dict:
        return self.data["tooltip"]

    @property
    def fit(self) -> dict:
        return self.data["fit"]

    @property
    def slots(self) -> list[slots.Slot]:
        return slots.read(self.data.get("slots"))

    def region(self, name: str) -> dict | None:
        value = self.data["regions"].get(name)
        return value if isinstance(value, dict) else None

    def bands(self) -> list[tuple[str, dict]]:
        return [(name, self.data["regions"][name]) for name in self.data["order"] if isinstance(self.data["regions"].get(name), dict)]

    def holder(self, item: str) -> tuple[str, dict] | None:
        return next(((name, region) for name, region in self.bands() if name in CHROME and item in [*region["left"], *region["right"]]), None)

    def frame(self) -> Frame:
        c = self.canvas
        return Frame(int(c["width"]), int(c["height"]), int(c["margin"]), int(c["gap"]), int(c["top"]), int(c["grid"]), int(c["columns"]))

    def tooltip_frame(self) -> Frame:
        t = self.tooltip
        return Frame(int(t["width"]), int(t["height"]), int(t["margin"]), int(t["gap"]), int(t["top"]), int(self.canvas["grid"]), chrome=False)

    def rows_fit(self, available: int, gap: int, chrome: bool) -> int:
        least = int(self.body["min_row_height"]) if chrome else int(self.tooltip["row_heights"]["visuals"])
        return max((available + gap) // (least + gap), 0)

    def per_row(self, chrome: bool) -> int:
        return int(self.body["per_row"]) if chrome else int(self.tooltip["per_row"])


def band_height(region: dict, lines: int, gap: int) -> int:
    return int(region["height"]) * lines + gap * (lines - 1) + 2 * int(region["padding"])


def inner(box: Box, padding: int) -> Box:
    return Box(box.x + padding, box.y + padding, box.width - 2 * padding, box.height - 2 * padding)


def carve(frame: Frame, bands: list[tuple[str, str, int]]) -> tuple[dict[str, Box], Box]:
    top, bottom = frame.top, frame.height - frame.margin
    boxes: dict[str, Box] = {}
    upper = _values()["sides"]["top"]
    for name, side, height in bands:
        if side == upper:
            boxes[name] = Box(frame.margin, top, frame.content_width, height)
            top += height + frame.gap
        else:
            bottom -= height
            boxes[name] = Box(frame.margin, bottom, frame.content_width, height)
            bottom -= frame.gap
    return boxes, Box(frame.margin, top, frame.content_width, max(bottom - top, 0))


def per_line(width: int, item_width: int, gap: int) -> int:
    return max(1, (width + gap) // (item_width + gap))


def problems(layout: object) -> list[str]:
    texts = _messages()
    if not isinstance(layout, dict):
        return [texts["layout_mapping"]]
    out = [texts["layout_key"].format(key=key, keys=config.listed(LAYOUT_KEYS)) for key in layout if key not in LAYOUT_KEYS]
    out += [texts["mapping"].format(where=key) for key in LAYOUT_SECTIONS if not isinstance(layout.get(key), dict)]
    if not (isinstance(layout.get("order"), list) and sorted(layout["order"]) == sorted(BANDS)):
        out.append(texts["order"].format(bands=config.listed(BANDS)))
    if out:
        return out
    out += _canvas_problems(layout["canvas"])
    if not out:
        out += slots.problems(layout.get("slots"), layout["canvas"])
    out += _region_problems(layout["regions"])
    if not out:
        holder = Layout(layout).holder(_values()["chrome_items"]["slicers"])
        if holder and not Layout(layout).region("slicers"):
            out.append(texts["holder"].format(name=holder[0]))
    out += _numbers("buttons", layout["buttons"], BUTTON_KEYS, BUTTON_KEYS)
    out += _numbers("budgets", layout["budgets"], BUDGET_KEYS, BUDGET_KEYS)
    out += _tooltip_problems(layout["tooltip"])
    out += _fit_problems(layout["fit"])
    return out


def _canvas_problems(canvas: dict) -> list[str]:
    out = _numbers("canvas", canvas, CANVAS_KEYS, CANVAS_POSITIVE, numeric=CANVAS_NUMBERS)
    out += image_problems(_messages()["canvas_background"], canvas.get("background"))
    if not out and canvas["grid"] > 0:
        most = (canvas["width"] - 2 * canvas["margin"] + canvas["gap"]) // (canvas["grid"] + canvas["gap"])
        if canvas["columns"] > most:
            out.append(_messages()["columns"].format(most=most))
    return out


def image_problems(where: str, background: object) -> list[str]:
    texts = _messages()
    if not isinstance(background, dict):
        return [texts["background_mapping"].format(where=where, keys=config.listed(BACKGROUND_KEYS))]
    out = [texts["background_key"].format(where=where, key=key, keys=config.listed(BACKGROUND_KEYS)) for key in background if key not in BACKGROUND_KEYS]
    image = background.get("image")
    if not (image == NONE or (isinstance(image, str) and image)):
        out.append(texts["image"].format(where=where))
    if background.get("scaling") not in SCALINGS:
        out.append(texts["scaling"].format(where=where, scalings=config.listed(SCALINGS)))
    if not (_whole(background.get("transparency")) and 0 <= background["transparency"] <= 100):
        out.append(texts["transparency"].format(where=where))
    return out


def _region_problems(regions: dict) -> list[str]:
    texts = _messages()
    out = [texts["region"].format(name=name, names=config.listed(REGION_NAMES)) for name in regions if name not in REGION_NAMES]
    out += [texts["missing"].format(name=name) for name in REGION_NAMES if name not in regions]
    if out:
        return out
    placed: dict[str, str] = {}
    for name, region in regions.items():
        if region == NONE and name != REGION["body"]:
            continue
        path = texts["region_path"].format(name=name)
        if not isinstance(region, dict):
            out.append(texts["mapping" if name == REGION["body"] else "band_mapping"].format(where=path))
            continue
        keys = REGION_KEYS[name]
        out += [texts["region_key"].format(name=name, key=key, keys=config.listed(keys)) for key in region if key not in keys]
        required = tuple(k for k in keys if k != REGION_FIELDS["capacity"])
        out += _numbers(path, region, required, REGION_POSITIVE[name], numeric=_numeric_keys(name))
        if name != REGION["body"]:
            if region.get(BAND["side"]) not in SIDES:
                out.append(texts["side"].format(name=name, sides=config.listed(SIDES)))
            if not _background(region.get(BAND["background"])):
                out.append(texts["background"].format(name=name))
        if name in CHROME:
            out += _item_problems(name, region, placed)
        if name == REGION["figures"] and region.get(REGION_FIELDS["style"]) not in FIGURE_STYLES:
            out.append(texts["figure_style"].format(styles=config.listed(FIGURE_STYLES)))
        if name == REGION["slicers"]:
            if region.get(REGION_FIELDS["overflow"]) not in OVERFLOW:
                out.append(texts["slicer_overflow"].format(overflows=config.listed(OVERFLOW)))
            if not isinstance(region.get(REGION_FIELDS["fill"]), bool):
                out.append(texts["slicer_fill"])
        if name == REGION["body"]:
            if _number(region.get("row_fill_min")) and not 0 <= region["row_fill_min"] <= 1:
                out.append(texts["row_fill_min"])
            if region.get("overflow") not in BODY_OVERFLOW:
                out.append(texts["body_overflow"].format(overflows=config.listed(BODY_OVERFLOW)))
            if _whole(region.get("row_height")) and _whole(region.get("min_row_height")) and region["min_row_height"] > region["row_height"]:
                out.append(texts["min_row_height"])
    return out


def _numeric_keys(name: str) -> tuple[str, ...]:
    return tuple(_values()["region_numbers"][name])


def _item_problems(name: str, region: dict, placed: dict[str, str]) -> list[str]:
    texts = _messages()
    out: list[str] = []
    for side in ("left", "right"):
        items = region.get(side)
        if not isinstance(items, list) or any(not isinstance(i, str) for i in items):
            out.append(texts["words"].format(name=name, side=side, items=config.listed(ITEMS)))
            continue
        for item in items:
            if item not in ITEMS:
                out.append(texts["word"].format(name=name, side=side, item=item, items=config.listed(ITEMS)))
            elif item in placed:
                out.append(texts["placed"].format(name=name, side=side, item=item, placed=placed[item]))
            else:
                placed[item] = name
    words = [*(region.get("left") or []), *(region.get("right") or [])] if not out else []
    if sum(w in FLEXIBLE for w in words) > 1:
        out.append(texts["flexible"].format(name=name, items=config.listed(FLEXIBLE)))
    if _values()["chrome_items"]["slicers"] in words and not (_whole(region.get("capacity")) and region["capacity"] > 0):
        out.append(texts["capacity"].format(name=name))
    return out


def _tooltip_problems(tooltip: dict) -> list[str]:
    out = _numbers("tooltip", tooltip, TOOLTIP_KEYS, TOOLTIP_POSITIVE, numeric=tuple(k for k in TOOLTIP_KEYS if k != "row_heights"))
    rows = tooltip.get("row_heights")
    if not isinstance(rows, dict) or any(not (_whole(rows.get(kind)) and rows[kind] > 0) for kind in ROW_KINDS):
        out.append(_messages()["row_heights"].format(kinds=config.listed(ROW_KINDS)))
    return out


def _fit_problems(fit: dict) -> list[str]:
    texts = _messages()
    out = [texts["fit_key"].format(key=key) for key in fit if key not in (*FIT_NUMBERS, "samples", "units")]
    out += [texts["fit_number"].format(key=key) for key in FIT_NUMBERS if not _positive(fit.get(key))]
    samples, units = fit.get("samples"), fit.get("units")
    if not isinstance(samples, dict) or any(not samples.get(kind) for kind in SAMPLE_KINDS):
        out.append(texts["samples"].format(kinds=config.listed(SAMPLE_KINDS)))
    if not isinstance(units, dict):
        return [*out, texts["units_mapping"]]
    out += [texts["unit_key"].format(key=key) for key in units if key not in ALL_UNIT_KEYS]
    out += [texts["unit_missing"].format(key=key) for key in UNIT_KEYS if not units.get(key)]
    if _number(units.get("precision")) and not (_whole(units["precision"]) and units["precision"] >= 0):
        out.append(texts["precision"])
    out += [texts["unit_text"].format(key=key) for key in ("currency_scale", "other_scale") if units.get(key) and not str(units[key]).isdigit()]
    out += [texts["unit_number"].format(key=key) for key in ("currency_min_digits", "precision") if not _number(units.get(key))]
    out += [texts["unit_list"].format(key=key) for key in ("never_scale", "currency_signs") if not _texts(units.get(key))]
    return out


def _numbers(where: str, section: dict, keys: tuple[str, ...], positive: tuple[str, ...], numeric: tuple[str, ...] | None = None) -> list[str]:
    texts = _messages()
    if not isinstance(section, dict):
        return [texts["mapping"].format(where=where)]
    numeric = keys if numeric is None else numeric
    out = [texts["key_missing"].format(where=where, key=key) for key in keys if key not in section]
    out += [texts["whole"].format(where=where, key=key) for key in numeric if key in section and not _whole(section[key])]
    out += [texts["not_negative"].format(where=where, key=key) for key in numeric if _whole(section.get(key)) and section[key] < 0 and key not in positive]
    out += [texts["positive"].format(where=where, key=key) for key in positive if _whole(section.get(key)) and section[key] <= 0]
    return out


def _background(value: object) -> bool:
    slot = config.data(*datafiles.REPORT_THEME)["slots"]
    prefix = _values()["colour_prefix"]
    return value == NONE or (
        isinstance(value, str) and bool(value) and (value.startswith(prefix) or (value.startswith(slot["open"]) and value.endswith(slot["close"])))
    )


def _positive(value: object) -> bool:
    return _number(value) and value > 0


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _texts(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
