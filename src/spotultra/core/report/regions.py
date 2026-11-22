import math
from dataclasses import dataclass

from ... import config
from . import slots
from .layout import Box, Frame

MESSAGES_PATH = ("messages", "core", "report.yaml")
LAYOUT_KEYS = ("canvas", "order", "regions", "buttons", "budgets", "tooltip", "fit", "slots")
LAYOUT_SECTIONS = ("canvas", "regions", "buttons", "budgets", "tooltip", "fit")
CANVAS_KEYS = ("width", "height", "margin", "top", "gap", "grid", "columns", "radius", "background")
CANVAS_NUMBERS = tuple(key for key in CANVAS_KEYS if key != "background")
BACKGROUND_KEYS = ("image", "scaling", "transparency")
SCALINGS = ("Fit", "Fill", "Normal")
CANVAS_POSITIVE = ("width", "height", "grid")
REGION_NAMES = ("header", "headline", "figures", "slicers", "body", "footer")
BANDS = tuple(name for name in REGION_NAMES if name != "body")
CHROME = ("header", "footer")
SIDES = ("top", "bottom")
ITEMS = ("title", "logo", "company", "navigation", "slicers", "banner", "open", "back")
FLEXIBLE = ("title", "banner")
FIGURE_STYLES = ("panels", "strip")
OVERFLOW = ("wrap", "refuse")
BODY_OVERFLOW = ("builder", "views", "pages")
BAND_KEYS = ("side", "height", "padding", "background")
REGION_KEYS = {
    "header": (*BAND_KEYS, "left", "right", "capacity"),
    "footer": (*BAND_KEYS, "left", "right", "capacity"),
    "headline": BAND_KEYS,
    "figures": (*BAND_KEYS, "context_height", "min_width", "style"),
    "slicers": (*BAND_KEYS, "width", "fill", "overflow"),
    "body": ("per_row", "row_height", "min_row_height", "row_fill_min", "overflow"),
}
REGION_POSITIVE = {
    "header": ("height",),
    "footer": ("height",),
    "headline": ("height",),
    "figures": ("height", "min_width"),
    "slicers": ("height", "width"),
    "body": ("per_row", "row_height", "min_row_height"),
}
BUTTON_KEYS = ("width", "height")
BUDGET_KEYS = ("page", "visuals", "subtitle_chars")
TOOLTIP_KEYS = ("width", "height", "margin", "gap", "top", "per_row", "row_heights")
TOOLTIP_POSITIVE = ("width", "height", "per_row")
ROW_KINDS = ("figures", "visuals")
FIT_NUMBERS = ("inner", "pt_px", "label_char", "value_char", "slicer_header_em", "slicer_input_em")
SAMPLE_KINDS = ("percent", "currency", "measure", "column")
UNIT_KEYS = ("currency_marker", "currency_word", "currency_scale", "other_scale")
ALL_UNIT_KEYS = (*UNIT_KEYS, "currency_signs", "currency_min_digits", "never_scale", "precision")
NONE = "none"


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
    for name, side, height in bands:
        if side == "top":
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
    if not isinstance(layout, dict):
        return ["must be a mapping"]
    out = [config.data(*MESSAGES_PATH)["regions"]["layout_key"].format(key=key, keys=config.listed(LAYOUT_KEYS)) for key in layout if key not in LAYOUT_KEYS]
    out += [f"`{key}` must be a mapping" for key in LAYOUT_SECTIONS if not isinstance(layout.get(key), dict)]
    if not (isinstance(layout.get("order"), list) and sorted(layout["order"]) == sorted(BANDS)):
        out.append(config.data(*MESSAGES_PATH)["regions"]["order"].format(bands=config.listed(BANDS)))
    if out:
        return out
    out += _canvas_problems(layout["canvas"])
    if not out:
        out += slots.problems(layout.get("slots"), layout["canvas"])
    out += _region_problems(layout["regions"])
    if not out:
        holder = Layout(layout).holder("slicers")
        if holder and not Layout(layout).region("slicers"):
            out.append(f"`regions.{holder[0]}` lists slicers, which take their width and height from the slicers region, and it is none")
    out += _numbers("buttons", layout["buttons"], BUTTON_KEYS, BUTTON_KEYS)
    out += _numbers("budgets", layout["budgets"], BUDGET_KEYS, BUDGET_KEYS)
    out += _tooltip_problems(layout["tooltip"])
    out += _fit_problems(layout["fit"])
    return out


def _canvas_problems(canvas: dict) -> list[str]:
    out = _numbers("canvas", canvas, CANVAS_KEYS, CANVAS_POSITIVE, numeric=CANVAS_NUMBERS)
    out += image_problems("canvas.background", canvas.get("background"))
    if not out and canvas["grid"] > 0:
        most = (canvas["width"] - 2 * canvas["margin"] + canvas["gap"]) // (canvas["grid"] + canvas["gap"])
        if canvas["columns"] > most:
            out.append(f"`canvas.columns` must be at most {most}, so a column is at least one grid step wide")
    return out


def image_problems(where: str, background: object) -> list[str]:
    if not isinstance(background, dict):
        return [config.data(*MESSAGES_PATH)["regions"]["background_mapping"].format(where=where, keys=config.listed(BACKGROUND_KEYS))]
    out = [
        config.data(*MESSAGES_PATH)["regions"]["background_key"].format(where=where, key=key, keys=config.listed(BACKGROUND_KEYS))
        for key in background
        if key not in BACKGROUND_KEYS
    ]
    image = background.get("image")
    if not (image == NONE or (isinstance(image, str) and image)):
        out.append(f"`{where}.image` must be none or the name of an image in the template's assets folder")
    if background.get("scaling") not in SCALINGS:
        out.append(config.data(*MESSAGES_PATH)["regions"]["scaling"].format(where=where, scalings=config.listed(SCALINGS)))
    if not (_whole(background.get("transparency")) and 0 <= background["transparency"] <= 100):
        out.append(f"`{where}.transparency` must be a whole number from 0 to 100")
    return out


def _region_problems(regions: dict) -> list[str]:
    out = [
        config.data(*MESSAGES_PATH)["regions"]["region"].format(name=name, names=config.listed(REGION_NAMES)) for name in regions if name not in REGION_NAMES
    ]
    out += [f"`regions.{name}` is missing" for name in REGION_NAMES if name not in regions]
    if out:
        return out
    placed: dict[str, str] = {}
    for name, region in regions.items():
        if region == NONE and name != "body":
            continue
        if not isinstance(region, dict):
            out.append(f"`regions.{name}` must be a mapping{'' if name == 'body' else ', or none'}")
            continue
        keys = REGION_KEYS[name]
        out += [config.data(*MESSAGES_PATH)["regions"]["region_key"].format(name=name, key=key, keys=config.listed(keys)) for key in region if key not in keys]
        required = tuple(k for k in keys if k != "capacity")
        out += _numbers(f"regions.{name}", region, required, REGION_POSITIVE[name], numeric=_numeric_keys(name))
        if name != "body":
            if region.get("side") not in SIDES:
                out.append(config.data(*MESSAGES_PATH)["regions"]["side"].format(name=name, sides=config.listed(SIDES)))
            if not _background(region.get("background")):
                out.append(f"`regions.{name}.background` must be none, a colour such as #E9EDF3 or a slot such as {{{{colors.band}}}}")
        if name in CHROME:
            out += _item_problems(name, region, placed)
        if name == "figures" and region.get("style") not in FIGURE_STYLES:
            out.append(config.data(*MESSAGES_PATH)["regions"]["figure_style"].format(styles=config.listed(FIGURE_STYLES)))
        if name == "slicers":
            if region.get("overflow") not in OVERFLOW:
                out.append(config.data(*MESSAGES_PATH)["regions"]["slicer_overflow"].format(overflows=config.listed(OVERFLOW)))
            if not isinstance(region.get("fill"), bool):
                out.append("`regions.slicers.fill` must be true or false")
        if name == "body":
            if _number(region.get("row_fill_min")) and not 0 <= region["row_fill_min"] <= 1:
                out.append("`regions.body.row_fill_min` must be between 0 and 1")
            if region.get("overflow") not in BODY_OVERFLOW:
                out.append(config.data(*MESSAGES_PATH)["regions"]["body_overflow"].format(overflows=config.listed(BODY_OVERFLOW)))
            if _whole(region.get("row_height")) and _whole(region.get("min_row_height")) and region["min_row_height"] > region["row_height"]:
                out.append("`regions.body.min_row_height` must not exceed `regions.body.row_height`")
    return out


def _numeric_keys(name: str) -> tuple[str, ...]:
    return {
        "header": ("height", "padding"),
        "footer": ("height", "padding"),
        "headline": ("height", "padding"),
        "figures": ("height", "padding", "context_height", "min_width"),
        "slicers": ("height", "padding", "width"),
        "body": ("per_row", "row_height", "min_row_height"),
    }[name]


def _item_problems(name: str, region: dict, placed: dict[str, str]) -> list[str]:
    out: list[str] = []
    for side in ("left", "right"):
        items = region.get(side)
        if not isinstance(items, list) or any(not isinstance(i, str) for i in items):
            out.append(config.data(*MESSAGES_PATH)["regions"]["words"].format(name=name, side=side, items=config.listed(ITEMS)))
            continue
        for item in items:
            if item not in ITEMS:
                out.append(config.data(*MESSAGES_PATH)["regions"]["word"].format(name=name, side=side, item=item, items=config.listed(ITEMS)))
            elif item in placed:
                out.append(f"`regions.{name}.{side}`: `{item}` is already placed in {placed[item]}")
            else:
                placed[item] = name
    words = [*(region.get("left") or []), *(region.get("right") or [])] if not out else []
    if sum(w in FLEXIBLE for w in words) > 1:
        out.append(config.data(*MESSAGES_PATH)["regions"]["flexible"].format(name=name, items=config.listed(FLEXIBLE)))
    if "slicers" in words and not (_whole(region.get("capacity")) and region["capacity"] > 0):
        out.append(f"`regions.{name}.capacity` must be a whole number above zero: how many slicers the {name} holds")
    return out


def _tooltip_problems(tooltip: dict) -> list[str]:
    out = _numbers("tooltip", tooltip, TOOLTIP_KEYS, TOOLTIP_POSITIVE, numeric=tuple(k for k in TOOLTIP_KEYS if k != "row_heights"))
    rows = tooltip.get("row_heights")
    if not isinstance(rows, dict) or any(not (_whole(rows.get(kind)) and rows[kind] > 0) for kind in ROW_KINDS):
        out.append(config.data(*MESSAGES_PATH)["regions"]["row_heights"].format(kinds=config.listed(ROW_KINDS)))
    return out


def _fit_problems(fit: dict) -> list[str]:
    out = [f"`fit.{key}` is not a fit value the writer reads" for key in fit if key not in (*FIT_NUMBERS, "samples", "units")]
    out += [f"`fit.{key}` must be a number above zero" for key in FIT_NUMBERS if not _positive(fit.get(key))]
    samples, units = fit.get("samples"), fit.get("units")
    if not isinstance(samples, dict) or any(not samples.get(kind) for kind in SAMPLE_KINDS):
        out.append(config.data(*MESSAGES_PATH)["regions"]["samples"].format(kinds=config.listed(SAMPLE_KINDS)))
    if not isinstance(units, dict):
        return [*out, "`fit.units` must be a mapping"]
    out += [f"`fit.units.{key}` is not a unit value the writer reads" for key in units if key not in ALL_UNIT_KEYS]
    out += [f"`fit.units.{key}` is missing" for key in UNIT_KEYS if not units.get(key)]
    if _number(units.get("precision")) and not (_whole(units["precision"]) and units["precision"] >= 0):
        out.append("`fit.units.precision` must be a whole number, zero or more")
    out += [
        f'`fit.units.{key}` must be a whole number as text, such as "1000"'
        for key in ("currency_scale", "other_scale")
        if units.get(key) and not str(units[key]).isdigit()
    ]
    out += [f"`fit.units.{key}` must be a number" for key in ("currency_min_digits", "precision") if not _number(units.get(key))]
    out += [f"`fit.units.{key}` must be a list of text" for key in ("never_scale", "currency_signs") if not _texts(units.get(key))]
    return out


def _numbers(where: str, section: dict, keys: tuple[str, ...], positive: tuple[str, ...], numeric: tuple[str, ...] | None = None) -> list[str]:
    if not isinstance(section, dict):
        return [f"`{where}` must be a mapping"]
    numeric = keys if numeric is None else numeric
    out = [f"`{where}.{key}` is missing" for key in keys if key not in section]
    out += [f"`{where}.{key}` must be a whole number" for key in numeric if key in section and not _whole(section[key])]
    out += [f"`{where}.{key}` must not be below zero" for key in numeric if _whole(section.get(key)) and section[key] < 0 and key not in positive]
    out += [f"`{where}.{key}` must be above zero" for key in positive if _whole(section.get(key)) and section[key] <= 0]
    return out


def _background(value: object) -> bool:
    return value == NONE or (isinstance(value, str) and bool(value) and (value.startswith("#") or (value.startswith("{{") and value.endswith("}}"))))


def _positive(value: object) -> bool:
    return _number(value) and value > 0


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _texts(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
