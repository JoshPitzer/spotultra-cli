import math
import re
import string
from dataclasses import dataclass, field

from ...errors import SpecError
from . import headers, regions

SLOT = re.compile(r"^\{\{\s*([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*)\s*\}\}$")
RULE_SECTIONS = ("card_zero", "grid_cost", "recency", "labels", "slicers", "limits", "behaviour", "prior_year", "formats", "model", "draft", "verify")
COLOUR = re.compile(r"^#[0-9A-Fa-f]{6}$")
FONT_POINTS = re.compile(r"^\d+(\.\d+)?pt$")
TEXT_SIZE = re.compile(r"^(\d+(?:\.\d+)?)(pt|px)$")
TEXT_STYLE_KEYS = ("fontFamily", "fontSize", "fontStyle", "fontWeight", "color", "textDecoration", "transform", "character_spacing", "alignment")
TEXT_ALIGNMENTS = ("left", "center", "right")
TYPOGRAPHY_KEYS = ("fontFamily", "fontSize", "fontWeight", "transform", "character_spacing")
FONT_WEIGHTS = ("normal", "bold", "lighter", "bolder", *(str(weight) for weight in range(100, 1000, 100)))
FONT_FALLBACKS = ("serif", "sans-serif", "monospace", "system-ui", "cursive", "fantasy")
THEME_KEYS = ("name", "data_colors", "colors", "fonts", "brand")
BRAND_KEYS = ("company", "logo", "logo_width")
OVERRIDE_KEYS = (*THEME_KEYS, "layout")
COMMON_KEYS = {"sort", "filters", "width", "labels", "top", "reference", "subtitle"}
RESERVED_KINDS = {"text", "catalog_component"}
FONT_RUNS = ("page_title", "company", "subtitle", "heading", "text")
FONT_NUMBERS = (
    "visual_title",
    "visual_subtitle",
    "data_label",
    "axis",
    "legend",
    "grid",
    "card_value",
    "card_label",
    "card_reference",
    "slicer_header",
    "slicer_item",
    "banner",
    "button",
    "headline",
)
CULTURE = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")
STYLE_KINDS = (
    "wording",
    "text_runs",
    "page",
    "container",
    "page_title",
    "text",
    "logo",
    "banner",
    "slicer",
    "headline",
    "card",
    "strip",
    "trend",
    "reference_labels",
    "button",
    "button_active",
    "navigation",
    "band",
    "grid",
    "heatmap",
    "chart",
    "databars",
    "reference_line",
)


@dataclass(frozen=True)
class Theme:
    name: str
    data_colors: list[str]
    colors: dict[str, str]
    fonts: dict[str, object]
    layout: dict[str, object]
    brand: dict[str, object] = field(default_factory=dict)
    power_bi: dict = field(default_factory=dict)
    styles: dict = field(default_factory=dict)

    @classmethod
    def from_data(cls, theme: dict, layout: dict, override: dict | None = None, power_bi: dict | None = None, styles: dict | None = None) -> "Theme":
        data = values_of(theme, layout, override)
        return cls(data["name"], data["data_colors"], data["colors"], data["fonts"], data["layout"], data["brand"], power_bi or {}, styles or {})

    def style(self, kind: str) -> dict:
        section = self.styles.get(kind)
        if not isinstance(section, dict):
            raise SpecError(f"styles.yaml has no `{kind}` section")
        return fill(section, self.values())

    def color(self, key: str) -> str:
        return self.colors[key]

    def font(self, key: str):
        return self.fonts[key]

    @property
    def fit(self) -> dict:
        return self.layout["fit"]

    def resolve(self, text: str) -> str:
        return str(fill({"value": text}, self.values())["value"])

    def values(self) -> dict:
        return {"name": self.name, "data_colors": self.data_colors, "colors": self.colors, "fonts": self.fonts, "brand": self.brand, "layout": self.layout}

    def power_bi_theme(self) -> dict:
        return fill(self.power_bi, self.values())


def values_of(theme: dict, layout: dict, override: dict | None = None) -> dict:
    return merged({**theme, "layout": layout}, override)


def merged(base: dict, override: dict | None) -> dict:
    out = {k: (merged(v, None) if isinstance(v, dict) else v) for k, v in base.items()}
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merged(out[key], value)
        else:
            out[key] = value
    return out


def fill(structure: dict, values: dict) -> dict:
    missing: list[str] = []
    filled = _fill(structure, values, "", missing)
    if missing:
        raise SpecError("\n".join(missing))
    return filled


def problems(structure: object, values: dict) -> list[str]:
    if not isinstance(structure, dict):
        return ["the Power BI theme must be a mapping"]
    missing: list[str] = []
    filled = _fill(structure, values, "", missing)
    if missing:
        return missing
    if not isinstance(filled.get("dataColors"), list) or not filled["dataColors"]:
        return ["`dataColors` must be a list of colours"]
    return []


def style_problems(structure: object, values: dict) -> list[str]:
    if not isinstance(structure, dict):
        return ["the styles must be a mapping of sections"]
    found = [f"`{kind}` section is missing" for kind in STYLE_KINDS if not isinstance(structure.get(kind), dict)]
    missing: list[str] = []
    _fill(structure, values, "", missing)
    return found + missing


def _fill(node, values: dict, where: str, missing: list[str]):
    if isinstance(node, dict):
        return {k: _fill(v, values, f"{where}.{k}" if where else str(k), missing) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill(v, values, f"{where}[{i}]", missing) for i, v in enumerate(node)]
    if isinstance(node, str):
        match = SLOT.match(node)
        if match:
            found, value = _lookup(values, match.group(1))
            if not found:
                missing.append(f"{where}: slot {node} names no theme value")
                return node
            if isinstance(value, dict):
                missing.append(f"{where}: slot {node} names a mapping, not a value")
                return node
            return value
        if "{{" in node or "}}" in node:
            missing.append(f"{where}: `{node}` is not a whole slot such as {{{{colors.ink}}}}")
    return node


def _lookup(values: dict, path: str) -> tuple[bool, object]:
    node: object = values
    for part in path.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return False, None
    return True, node


def rule_problems(structure: object) -> list[str]:
    if not isinstance(structure, dict):
        return ["the rules must be a mapping of sections"]
    return [f"`{section}` section is missing" for section in RULE_SECTIONS if not isinstance(structure.get(section), dict)]


VISUAL_ENTRY_KEYS = ("visual", "style", "roles", "options", "labels", "axis")
KNOWN_OPTIONS = ("heatmap", "databars")
SECTION_KEYS = {"heatmap": ("objects", "low", "high", "nulls"), "chart": ("objects", "container", "low", "high", "nulls"), "logo": ("container", "scaling")}
TRANSFORMS = ("none", "upper", "lower")
SYNC_KEYS = ("enabled", "field_changes", "filter_changes")
NULL_STRATEGIES = ("asZero", "asNull")
RULE_KEYS = {
    "card_zero": ("suffix", "functions"),
    "grid_cost": ("style", "min_columns", "min_tables"),
    "recency": ("gap_days",),
    "labels": ("default", "time_category", "series", "several_measures"),
    "slicers": ("default", "date", "modes"),
    "limits": ("views", "strip_min", "strip_max", "reference_labels", "label_fit"),
    "behaviour": ("slicers_sync", "buttons_filter_other_visuals", "charts_show_card_tooltips", "charts_value_gradient", "visual_titles", "report"),
    "prior_year": (
        "name",
        "description",
        "change_name",
        "change_description",
        "change_format",
        "points_description",
        "points_format",
        "points_scale",
        "folder",
    ),
    "formats": ("date",),
    "model": ("culture", "measures_table", "measures_description", "codes_folder", "key_suffix", "sort_suffix", "else_sort"),
    "draft": (
        "date_table",
        "date_column",
        "calendar_expression",
        "year",
        "quarter",
        "quarter_label",
        "month",
        "month_format",
        "month_sort",
        "month_start",
        "month_start_format",
        "split_words",
        "datetime_suffix",
        "date_suffix",
        "freshness_table",
        "freshness",
    ),
    "verify": ("slow_seconds",),
}
FRESHNESS_KEYS = ("name", "format", "folder", "description")
PRIOR_YEAR_WORDS = ("name", "description", "change_name", "change_description", "points_description")
REPORT_BEHAVIOURS = ("use_stylable_visual_container_header", "default_drill_filter_other_visuals", "allow_change_filter_types")
WORDING = {
    "open_button_label": {"name"},
    "view_button": {"label"},
    "view_button_active": {"label"},
    "open_button": {"name"},
    "back_button": {"name"},
    "back_button_tooltip": {"name"},
    "tooltip_page": {"name"},
    "overflow_view": {"n"},
    "overflow_page": {"name", "n"},
}
TEXT_RUNS = ("page_title", "page_subtitle", "company", "heading", "lead", "body")
VISUAL_STYLES = ("chart", "grid", "plain")


def template_problems(template: dict, override: dict | None = None) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    theme, layout = template.get("theme"), template.get("layout")
    if not isinstance(theme, dict):
        return [("theme", "must be a mapping")]
    found += [("theme", f"`{key}` is not a theme value; the theme holds {', '.join(THEME_KEYS)}") for key in theme if key not in THEME_KEYS]
    if override:
        found += [
            ("theme", f"the override names no theme value `{key}`; the theme holds {', '.join(THEME_KEYS)}, and layout for layout.yaml")
            for key in override
            if key not in OVERRIDE_KEYS
        ]
    if not isinstance(layout, dict):
        found.append(("layout", "must be a mapping"))
    if found:
        return found
    values = values_of(theme, layout, override)
    found += [("theme", p) for p in _theme_problems(values)]
    found += [("layout", p) for p in regions.problems(values["layout"])]
    found += [("visuals", p) for p in _visual_problems(template.get("visuals"))]
    found += [("rules", p) for p in _rule_key_problems(template.get("rules"), values)]
    found += [("styles", p) for p in _style_key_problems(template.get("styles"))]
    found += [("layout", p) for p in _slot_slicer_problems(values["layout"], template.get("rules"), values)]
    found += [("layout", p) for p in _slot_figure_problems(values["layout"], values)]
    found += [("layout", p) for p in _slot_visual_problems(values["layout"], values, template.get("visuals"))]
    found += [("layout", p) for p in _slot_control_problems(values["layout"], values)]
    found += [("layout", p) for p in _slot_header_problems(values["layout"], values)]
    for index, slot in enumerate(values["layout"].get("slots") or []):
        nav = slot.get("navigation") if isinstance(slot, dict) else None
        if isinstance(nav, dict) and isinstance(nav.get("label"), dict):
            found.extend(
                ("layout", f"`slots[{index}].navigation.label.typography{problem}")
                for problem in text_run_problems(nav["label"].get("typography"), require_typography=True)
            )
    if not any(kind in ("theme", "layout") for kind, _ in found):
        found += [("layout", p) for p in _background_problems(values)]
        found += _asset_problems(values, template.get("assets") or {})
        found += [("power-bi-theme", p) for p in problems(template.get("power-bi-theme"), values)]
        found += [("styles", p) for p in style_problems(template.get("styles"), values)]
    return found


def _slot_slicer_problems(layout: dict, rules: object, values: dict) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    modes = rules.get("slicers", {}).get("modes", {}) if isinstance(rules, dict) and isinstance(rules.get("slicers"), dict) else {}
    modes = modes if isinstance(modes, dict) else {}
    out: list[str] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("slicer"), dict):
            continue
        where, chosen = f"slots[{index}].slicer", entry["slicer"]
        if "mode" in chosen and (not isinstance(chosen["mode"], str) or chosen["mode"] not in modes):
            out.append(f"`{where}.mode` must be one of the slicer modes: {', '.join(modes)}")
        mode = modes.get(chosen.get("mode")) if isinstance(chosen.get("mode"), str) else None
        native = mode.get("mode") if isinstance(mode, dict) else mode
        if str(native or "").lower() in ("between", "before", "after", "lessthan", "greaterthan") and chosen.get("field_type") == "text":
            out.append(f"`{where}.field_type`: a range mode requires a date or number field")
        for part in ("objects", "container"):
            if part not in chosen:
                continue
            out += _object_problems(f"{where}.{part}", chosen[part])
            missing: list[str] = []
            filled = _fill(chosen[part], values, f"{where}.{part}", missing)
            out += missing
            if part == "objects" and isinstance(filled, dict) and isinstance(filled.get("layout"), list):
                for item in filled["layout"]:
                    properties = item.get("properties") if isinstance(item, dict) else None
                    if not isinstance(properties, dict):
                        continue
                    for key in ("rowCount", "columnCount"):
                        if key in properties and not (_whole(properties[key]) and properties[key] > 0):
                            out.append(f"`{where}.objects.layout.{key}` must be a whole number above zero")
                    if "cellPadding" in properties and not (_number(properties["cellPadding"]) and properties["cellPadding"] >= 0):
                        out.append(f"`{where}.objects.layout.cellPadding` must be a number, zero or more")
    return out


def visual_options(entry: dict) -> set[str]:
    declared = entry.get("options")
    options = {option for option in declared if isinstance(option, str)} if isinstance(declared, list) else set()
    if entry.get("style") == "grid" and entry.get("visual") in ("tableEx", "pivotTable"):
        options.update(("heatmap", "databars"))
    return options


def visual_effect_problems(style: dict, registry: object) -> list[str]:
    identity = style.get("visual")
    entry = registry.get(identity) if isinstance(registry, dict) and isinstance(identity, str) else None
    if not isinstance(entry, dict):
        return []
    out = []
    if style.get("gradient") and not entry.get("axis"):
        out.append("the reviewed value gradient requires a bar or column visual")
    options = visual_options(entry)
    for option in ("heatmap", "databars"):
        if style.get(option) and option not in options:
            out.append(f"the reviewed {option} requires a visual supporting that effect")
    if entry.get("visual") in ("pieChart", "donutChart"):
        objects = style.get("objects")
        labels = objects.get("labels") if isinstance(objects, dict) else None
        for item in labels if isinstance(labels, list) else []:
            properties = item.get("properties") if isinstance(item, dict) else None
            position = properties.get("labelPosition") if isinstance(properties, dict) else None
            if position is not None and position not in ("Auto", "InsideEnd", "InsideCenter", "InsideBase", "OutsideEnd"):
                out.append(f"staged label position {position!r} needs a Cartesian chart")
    return out


def _slot_visual_problems(layout: dict, values: dict, registry: object = None) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    out = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("visual"), dict):
            continue
        chosen = entry["visual"]
        where = f"slots[{index}].visual"
        effective = {**chosen, "objects": _fill(chosen.get("objects") or {}, values, f"{where}.objects", [])}
        out += [f"`{where}`: {problem}" for problem in visual_effect_problems(effective, registry)]
        identity = chosen.get("visual")
        if identity is not None:
            native = registry.get(identity) if isinstance(registry, dict) and isinstance(identity, str) else None
            if not isinstance(native, dict):
                out.append(f"`{where}.visual` must name a kind from visuals.yaml")
            elif native.get("style") != chosen.get("kind"):
                out.append(f"`{where}.visual` must belong to the reviewed {chosen.get('kind')} family")
        if isinstance(chosen.get("palette"), list):
            out += [f"`{where}.palette` must contain only #RRGGBB colours" for color in chosen["palette"] if not _colour(color)]
        if isinstance(chosen.get("databars"), list):
            for item in chosen["databars"]:
                if not isinstance(item, dict):
                    continue
                for key in ("positive", "negative", "axis"):
                    color = item.get(key)
                    if (key == "positive" or color is not None) and not _colour(color):
                        out.append(f"`{where}.databars.{key}` must be a #RRGGBB colour{' or null' if key != 'positive' else ''}")
        for part in ("objects", "container"):
            if part not in chosen:
                continue
            where = f"slots[{index}].visual.{part}"
            out += _object_problems(where, chosen[part])
            missing = []
            _fill(chosen[part], values, where, missing)
            out += missing
    return out


def _slot_figure_problems(layout: dict, values: dict) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    out: list[str] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("figure"), dict):
            continue
        where, chosen = f"slots[{index}].figure", entry["figure"]
        for part in ("objects", "container"):
            if part not in chosen:
                continue
            out += _object_problems(f"{where}.{part}", chosen[part])
            missing: list[str] = []
            filled = _fill(chosen[part], values, f"{where}.{part}", missing)
            out += missing
            numeric = (
                {
                    "spacing": ("verticalSpacing",),
                    "padding": ("paddingUniform",),
                    "layout": ("paddingUniform",),
                    "shapeCustomRectangle": ("rectangleRoundedCurve",),
                }
                if part == "objects"
                else {"border": ("radius",)}
            )
            if isinstance(filled, dict):
                for kind, keys in numeric.items():
                    for item in filled.get(kind, []) if isinstance(filled.get(kind), list) else []:
                        properties = item.get("properties") if isinstance(item, dict) else None
                        if not isinstance(properties, dict):
                            continue
                        for key in keys:
                            if key in properties and not (_number(properties[key]) and math.isfinite(properties[key]) and properties[key] >= 0):
                                out.append(f"`{where}.{part}.{kind}.{key}` must be a finite number, zero or more")
            if part == "objects" and isinstance(filled, dict):
                for role in ("value", "label"):
                    for item in filled.get(role, []) if isinstance(filled.get(role), list) else []:
                        properties = item.get("properties") if isinstance(item, dict) else None
                        if not isinstance(properties, dict) or "fontSize" not in properties:
                            continue
                        size = properties["fontSize"]
                        if not (_number(size) and math.isfinite(size) and size > 0):
                            out.append(f"`{where}.objects.{role}.fontSize` must be a finite numeric size above zero")
        if "label_text" in chosen:
            text = chosen["label_text"]
            if not isinstance(text, dict):
                out.append(f"`{where}.label_text` must be a mapping of transform and character_spacing")
            else:
                out += [f"`{where}.label_text.{key}` is not a label text setting" for key in text if key not in ("transform", "character_spacing")]
                out += [f"`{where}.label_text{problem}" for problem in text_run_problems(text)]
                if text.get("transform", "none") not in TRANSFORMS:
                    out.append(f"`{where}.label_text.transform` must be one of {', '.join(TRANSFORMS)}")
                if text.get("character_spacing", "") not in ("", " ", "\u2009", "\u200a"):
                    out.append(f"`{where}.label_text.character_spacing` must be empty or one ordinary, thin or hair space")
    return out


def _slot_control_problems(layout: dict, values: dict) -> list[str]:
    entries = layout.get("slots")
    if not isinstance(entries, list):
        return []
    out, seen = [], set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get("control"), dict):
            continue
        items = entry["control"].get("items")
        if not isinstance(items, list):
            continue
        for child, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            where = f"slots[{index}].control.items[{child}]"
            identity = item.get("id")
            if isinstance(identity, str):
                if identity in seen:
                    out.append(f"`{where}.id` must be unique across control slots")
                seen.add(identity)
            for part in ("objects", "container"):
                if part not in item:
                    continue
                out += _object_problems(f"{where}.{part}", item[part])
                missing: list[str] = []
                filled = _fill(item[part], values, f"{where}.{part}", missing)
                out += missing
                if part == "objects" and isinstance(filled, dict) and isinstance(filled.get("shape"), list):
                    for shape in filled["shape"]:
                        if not isinstance(shape, dict) or not isinstance(shape.get("properties"), dict):
                            continue
                        for key in ("rectangleRoundedCurve", "roundEdge"):
                            if key in shape["properties"] and (type(shape["properties"][key]) is not int or shape["properties"][key] < 0):
                                out.append(f"`{where}.objects.shape.{key}` must be a whole number, zero or above")
            missing = []
            label = _fill(item.get("label_style"), values, f"{where}.label_style", missing)
            out += missing
            typography = {key: value for key, value in label.items() if key != "alignment"} if isinstance(label, dict) else label
            out += [f"`{where}.label_style{problem}" for problem in text_run_problems(typography, require_typography=item.get("label") is not None)]
            if isinstance(label, dict) and "alignment" in label and label["alignment"] not in ("left", "center", "right"):
                out.append(f"`{where}.label_style.alignment` must be left, center or right")
    return out


def _slot_header_problems(layout: dict, values: dict) -> list[str]:
    out = []
    for index, slot in enumerate(layout.get("slots") or []):
        header = slot.get("header") if isinstance(slot, dict) else None
        if not isinstance(header, dict):
            continue
        surface = header.get("surface")
        if isinstance(surface, dict):
            for part in ("objects", "container"):
                out += _object_problems(f"slots[{index}].header.surface.{part}", surface.get(part))
                _fill(surface.get(part), values, f"slots[{index}].header.surface.{part}", out)
            filled_surface = _fill(surface, values, f"slots[{index}].header.surface", [])
            out += [f"slots[{index}]: {problem}" for problem in headers.definition_problems({**header, "surface": filled_surface})]
        for child in header.get("items", []) if isinstance(header.get("items"), list) else []:
            if not isinstance(child, dict) or child.get("kind") != "text" or not isinstance(child.get("style"), dict):
                continue
            where = f"slots[{index}].header.{child.get('id', 'text')}"
            style = _fill(child["style"], values, where, out)
            out += [
                f"{where}: {problem}"
                for problem in text_run_problems({key: value for key, value in style.items() if key != "alignment"}, require_typography=True)
            ]
            if style.get("alignment") not in ("left", "center", "right"):
                out.append(f"{where}.alignment must be left, center or right")
            if (
                isinstance(child.get("content"), dict)
                and "intent" in child["content"]
                and (style.get("transform", "none") != "none" or style.get("character_spacing", ""))
            ):
                out.append(f"{where}: dynamic header text requires normal case and spacing")
    return out


def _asset_problems(values: dict, assets: dict) -> list[tuple[str, str]]:
    named = (("theme", "brand.logo", values["brand"]["logo"]), ("layout", "canvas.background.image", values["layout"]["canvas"]["background"]["image"]))
    named = [
        *named,
        *(
            ("layout", f"slots[{index}].navigation.selected_asset", slot["navigation"]["selected_asset"])
            for index, slot in enumerate(values["layout"].get("slots") or [])
            if slot.get("navigation", {}).get("selected_asset")
        ),
        *(
            ("layout", f"slots[{index}].header.{child['id']}.asset", child["asset"])
            for index, slot in enumerate(values["layout"].get("slots") or [])
            for child in slot.get("header", {}).get("items", [])
            if child.get("kind") == "image"
        ),
    ]
    known = ", ".join(sorted(assets)) or "none"
    return [
        (
            kind,
            f"`{where}`: {name} is not in the template's assets folder (it holds {known}); "
            "`spotultra report-template asset <template> --file <image>` adds one",
        )
        for kind, where, name in named
        if name != regions.NONE and name not in assets
    ]


def _background_problems(values: dict) -> list[str]:
    missing: list[str] = []
    for name, region in regions.Layout(values["layout"]).bands():
        if region["background"] != regions.NONE:
            filled = _fill({"background": region["background"]}, values, f"regions.{name}", missing)
            if not missing and not _colour(filled["background"]):
                missing.append(f"regions.{name}.background: `{region['background']}` is not a colour")
    return missing


def _theme_problems(theme: dict) -> list[str]:
    out: list[str] = []
    if not isinstance(theme.get("data_colors"), list) or not theme["data_colors"]:
        out.append("`data_colors` must be a list of colours")
    for key in ("colors", "fonts", "brand"):
        if not isinstance(theme.get(key), dict):
            out.append(f"`{key}` must be a mapping")
    if out:
        return out
    out += [f"`brand.{key}` is not a brand value the writer reads ({', '.join(BRAND_KEYS)})" for key in theme["brand"] if key not in BRAND_KEYS]
    if not isinstance(theme["brand"].get("company"), str):
        out.append("`brand.company` must be text, empty for none")
    if not (isinstance(theme["brand"].get("logo"), str) and theme["brand"]["logo"]):
        out.append("`brand.logo` must be none or the name of an image in the template's assets folder")
    if not (_whole(theme["brand"].get("logo_width")) and theme["brand"]["logo_width"] > 0):
        out.append("`brand.logo_width` must be a whole number above zero")
    if not isinstance(theme.get("name"), str) or not re.match(r"^[A-Za-z0-9 _-]+$", theme["name"]):
        out.append("`name` must be letters, digits, spaces, _ or - (it names the theme file)")
    for key in ("family", "family_semibold"):
        if not isinstance(theme["fonts"].get(key), str) or not theme["fonts"][key]:
            out.append(f"`fonts.{key}` must be a font family as text")
    out += [f"`fonts.{key}` must be a number above zero (a visual property)" for key in FONT_NUMBERS if not _positive(theme["fonts"].get(key))]
    out += [
        f"`fonts.{key}` must be points such as 9pt (a text run)"
        for key in FONT_RUNS
        if not (isinstance(theme["fonts"].get(key), str) and FONT_POINTS.match(theme["fonts"][key]))
    ]
    out += [
        f"`fonts.{key}` must be a number (visual properties) or points such as 9pt (text runs)"
        for key, value in theme["fonts"].items()
        if key not in ("family", "family_semibold", *FONT_NUMBERS, *FONT_RUNS)
        and not _positive(value)
        and not (isinstance(value, str) and FONT_POINTS.match(value))
    ]
    out += [f"`colors.{key}` must be a colour such as #1B8CF5" for key, value in theme["colors"].items() if not _colour(value)]
    if any(not _colour(value) for value in theme["data_colors"]):
        out.append("`data_colors` must be colours such as #1B8CF5")
    return out


def _visual_problems(visuals: object) -> list[str]:
    if not isinstance(visuals, dict) or not visuals:
        return ["must be a mapping of visual kinds"]
    out: list[str] = []
    role_keys = {k for e in visuals.values() if isinstance(e, dict) and isinstance(e.get("roles"), dict) for k in e["roles"]}
    option_names = {option for entry in visuals.values() if isinstance(entry, dict) for option in visual_options(entry)}
    for name, entry in visuals.items():
        if not isinstance(name, str) or not name:
            out.append("every visual kind needs a name")
            continue
        if name in COMMON_KEYS or name in RESERVED_KINDS or name in role_keys or name in option_names:
            out.append(f"`{name}` cannot name a visual kind: it is a key a visual takes, a field key or an option")
            continue
        if not isinstance(entry, dict):
            out.append(f"`{name}` must be a mapping")
            continue
        out += [f"`{name}.{key}` is not a key a visual kind takes" for key in entry if key not in VISUAL_ENTRY_KEYS]
        roles_here = set(entry["roles"]) if isinstance(entry.get("roles"), dict) else set()
        out += [
            f"`{name}.roles.{key}` collides with a key every visual takes, an option or a text-box key"
            for key in roles_here
            if key in COMMON_KEYS or key in option_names or key in ("text", "body")
        ]
        for option in entry.get("options") if isinstance(entry.get("options"), list) else []:
            if option not in KNOWN_OPTIONS:
                out.append(f"`{name}.options`: `{option}` is not an option the writer knows ({', '.join(KNOWN_OPTIONS)})")
            elif entry.get("style") != "grid":
                out.append(f"`{name}.options`: `{option}` applies to the grid style only")
            elif option in roles_here or option in COMMON_KEYS:
                out.append(f"`{name}.options`: `{option}` collides with a field key or a key every visual takes")
        if not isinstance(entry.get("visual"), str) or not entry["visual"]:
            out.append(f"`{name}.visual` must be a Power BI visual type as text")
        if entry.get("style") not in VISUAL_STYLES:
            out.append(f"`{name}.style` must be one of {', '.join(VISUAL_STYLES)}")
        roles = entry.get("roles")
        if not isinstance(roles, dict) or not roles or not _texts(list(roles)) or not _texts(list(roles.values())):
            out.append(f"`{name}.roles` must map report.yaml keys to Power BI roles, both text")
        if "options" in entry and not _texts(entry["options"]):
            out.append(f"`{name}.options` must be a list of option names")
        out += [f"`{name}.{key}` must be true or false" for key in ("axis", "labels") if key in entry and not isinstance(entry[key], bool)]
    return out


def _rule_key_problems(rules: object, values: dict | None = None) -> list[str]:
    out = rule_problems(rules)
    if out:
        return out
    out += [f"`{section}` is not a rules section the writer reads" for section in rules if section not in RULE_SECTIONS]
    for section, keys in RULE_KEYS.items():
        out += [f"`{section}.{key}` is missing" for key in keys if rules[section].get(key) is None]
        out += [f"`{section}.{key}` is not a key of `{section}`" for key in rules[section] if key not in keys]
    if out:
        return out
    if _number(rules["recency"]["gap_days"]) and rules["recency"]["gap_days"] < 0:
        out.append("`recency.gap_days` must not be below zero")
    out += [
        f"`limits.{key}` must be a whole number of one or more"
        for key in ("views", "strip_min", "strip_max")
        if not (_whole(rules["limits"][key]) and rules["limits"][key] >= 1)
    ]
    if not isinstance(rules["limits"]["label_fit"], bool):
        out.append("`limits.label_fit` must be true or false")
    if _whole(rules["limits"]["strip_min"]) and _whole(rules["limits"]["strip_max"]) and rules["limits"]["strip_min"] > rules["limits"]["strip_max"]:
        out.append("`limits.strip_min` must not exceed `limits.strip_max`")
    if not _whole(rules["limits"]["reference_labels"]) or rules["limits"]["reference_labels"] < 0:
        out.append("`limits.reference_labels` must be a whole number, zero or more")
    out += [f"`{k}` must be a number" for k in ("grid_cost.min_columns", "grid_cost.min_tables", "recency.gap_days") if not _number(_at(rules, k))]
    if not _texts(rules["card_zero"]["functions"]) or not rules["card_zero"]["functions"]:
        out.append("`card_zero.functions` must be a list of DAX function names, at least one")
    if not isinstance(rules["card_zero"]["suffix"], str) or not rules["card_zero"]["suffix"].strip():
        out.append("`card_zero.suffix` must be text")
    if rules["grid_cost"]["style"] not in VISUAL_STYLES:
        out.append(f"`grid_cost.style` must be one of {', '.join(VISUAL_STYLES)}")
    if not _positive(rules["prior_year"]["points_scale"]):
        out.append("`prior_year.points_scale` must be a number above zero")
    if not _positive(rules["verify"]["slow_seconds"]):
        out.append("`verify.slow_seconds` must be a number above zero")
    out += [f"`model.{key}` must be text" for key in RULE_KEYS["model"] if not isinstance(rules["model"][key], str) or not rules["model"][key]]
    if rules["model"]["else_sort"] not in ("first", "last"):
        out.append("`model.else_sort` must be first or last")
    out += [
        f"`draft.{key}` must be text"
        for key in RULE_KEYS["draft"]
        if key not in ("freshness", "split_words") and (not isinstance(rules["draft"][key], str) or not rules["draft"][key])
    ]
    if not isinstance(rules["draft"]["split_words"], bool):
        out.append("`draft.split_words` must be true or false")
    out += [f"`draft.quarter_label`{p}" for p in _placeholder_problems(rules["draft"]["quarter_label"], {"year", "quarter"})]
    fresh = rules["draft"]["freshness"]
    if not isinstance(fresh, dict) or any(not isinstance(fresh.get(key), str) or not fresh[key] for key in FRESHNESS_KEYS):
        out.append(f"`draft.freshness` must give text for {', '.join(FRESHNESS_KEYS)}")
    out += [f"`prior_year.{key}`{p}" for key in PRIOR_YEAR_WORDS for p in _placeholder_problems(rules["prior_year"][key], {"measure"})]
    out += [
        f"`prior_year.{key}` must hold {{measure}}, or every compared measure gets the same name"
        for key in ("name", "change_name")
        if isinstance(rules["prior_year"][key], str) and "{measure}" not in rules["prior_year"][key]
    ]
    if isinstance(rules["model"]["culture"], str) and not CULTURE.match(rules["model"]["culture"]):
        out.append("`model.culture` must be a culture code such as en-US")
    out += [
        f"`draft.{key}` may not hold a double quote"
        for key in RULE_KEYS["draft"]
        if key != "freshness" and isinstance(rules["draft"][key], str) and '"' in rules["draft"][key]
    ]
    out += [
        f"`draft.{key}` may not hold [ or ]"
        for key in ("date_table", "date_column")
        if isinstance(rules["draft"][key], str) and any(c in rules["draft"][key] for c in "[]")
    ]
    out += [f"`prior_year.{key}` must be text" for key in ("change_format", "points_format", "folder") if not isinstance(rules["prior_year"][key], str)]
    if not isinstance(rules["formats"]["date"], str) or not rules["formats"]["date"]:
        out.append("`formats.date` must be a format string")
    out += [f"`labels.{key}` must be true or false" for key in RULE_KEYS["labels"] if not isinstance(rules["labels"][key], bool)]
    slicers = rules["slicers"]
    if (
        not isinstance(slicers["modes"], dict)
        or not slicers["modes"]
        or not _texts(list(slicers["modes"]))
        or any(not _mode(v) for v in slicers["modes"].values())
    ):
        out.append(
            "`slicers.modes` must map slicer words to Power BI modes: text, {mode: text, objects: mapping}, "
            "or {visual: text, objects: mapping, container: mapping} for a slicer visual of its own"
        )
    else:
        out += [f"`slicers.modes` keys must be lower case: `{w}`" for w in slicers["modes"] if w != w.lower()]
        for word, chosen in slicers["modes"].items():
            for part in ("objects", "container"):
                if isinstance(chosen, dict) and chosen.get(part):
                    out += _object_problems(f"slicers.modes.{word}.{part}", chosen[part])
                    missing: list[str] = []
                    _fill(chosen[part], values or {}, f"slicers.modes.{word}.{part}", missing)
                    out += missing
        out += [
            f"`slicers.{key}` must be one of the modes: {', '.join(slicers['modes'])}"
            for key in ("default", "date")
            if not isinstance(slicers[key], str) or slicers[key] not in slicers["modes"]
        ]
    behaviour = rules["behaviour"]
    out += [
        f"`behaviour.{key}` must be true or false"
        for key in ("buttons_filter_other_visuals", "charts_show_card_tooltips", "charts_value_gradient", "visual_titles")
        if not isinstance(behaviour[key], bool)
    ]
    sync = behaviour["slicers_sync"]
    if not isinstance(sync, dict) or any(not isinstance(sync.get(key), bool) for key in SYNC_KEYS):
        out.append(f"`behaviour.slicers_sync` must give true or false for {', '.join(SYNC_KEYS)}")
    report = behaviour["report"]
    if not isinstance(report, dict) or any(not isinstance(report.get(key), bool) for key in REPORT_BEHAVIOURS):
        out.append(f"`behaviour.report` must give true or false for {', '.join(REPORT_BEHAVIOURS)}")
    return out


def text_run_problems(run: object, require_typography: bool = False) -> list[str]:
    if not isinstance(run, dict):
        return ["` must be a mapping of text style"]
    out = [f".{key}` is not a supported text style" for key in run if key not in TEXT_STYLE_KEYS]
    if require_typography:
        out += [f".{key}` is required" for key in TYPOGRAPHY_KEYS if key not in run]
    for key, value in run.items():
        if not require_typography and isinstance(value, str) and SLOT.fullmatch(value):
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
                    out.append(f".{key}` must be a full font stack ending with a generic fallback ({', '.join(FONT_FALLBACKS)})")
        elif key == "alignment" and value not in TEXT_ALIGNMENTS:
            out.append(f".{key}` must be {', '.join(TEXT_ALIGNMENTS)}")
        elif key == "fontWeight" and value not in FONT_WEIGHTS:
            out.append(f".{key}` must be normal, bold, lighter, bolder or a string from 100 to 900 in steps of 100")
        elif key == "fontStyle" and value not in ("normal", "italic", "oblique"):
            out.append(f".{key}` must be normal, italic or oblique")
        elif key == "transform" and value not in TRANSFORMS:
            out.append(f".{key}` must be one of {', '.join(TRANSFORMS)}")
        elif key == "character_spacing" and (not isinstance(value, str) or any(char not in " \u2009\u200a" for char in value)):
            out.append(f".{key}` must be empty or contain only ordinary, thin or hair spaces")
        elif key == "color" and not _colour(value):
            out.append(f".{key}` must be a colour or a slot")
        elif key == "textDecoration" and value not in ("none", "underline", "overline", "line-through"):
            out.append(f".{key}` must be none, underline, overline or line-through")
    return out


def _style_key_problems(styles: object) -> list[str]:
    if not isinstance(styles, dict) or any(not isinstance(styles.get(k), dict) for k in ("wording", "text_runs", "heatmap", "chart")):
        return []
    out: list[str] = [f"`{kind}` is not a styles section the writer reads" for kind in styles if kind not in STYLE_KINDS]
    for kind, section in styles.items():
        if kind in ("wording", "text_runs", "container") or not isinstance(section, dict):
            continue
        allowed = SECTION_KEYS.get(kind, ("objects", "container"))
        out += [f"`{kind}.{key}` is not a key of a styles section ({', '.join(allowed)})" for key in section if key not in allowed]
    out += [f"`wording.{key}` is not a wording the writer uses" for key in styles["wording"] if key not in WORDING]
    out += [f"`text_runs.{key}` is not a text run the writer uses" for key in styles["text_runs"] if key not in TEXT_RUNS]
    if isinstance(styles.get("databars"), dict) and not (isinstance(styles["databars"].get("objects"), dict) and styles["databars"]["objects"]):
        out.append("`databars.objects` must hold the column formatting the writer binds per measure")
    for key in TEXT_RUNS:
        run = styles["text_runs"].get(key)
        if isinstance(run, dict):
            out += [f"`text_runs.{key}{problem}" for problem in text_run_problems(run)]
    for kind in STYLE_KINDS:
        section = styles.get(kind)
        if kind in ("wording", "text_runs") or not isinstance(section, dict):
            continue
        for part in ("objects", "container") if kind != "container" else ("",):
            objects = section.get(part) if part else section
            if objects is not None:
                out += _object_problems(f"{kind}{'.' + part if part else ''}", objects)
    for section in ("heatmap", "chart"):
        for key in ("low", "high"):
            value = styles[section].get(key)
            if value is not None and not (isinstance(value, str) and (SLOT.match(value) or _colour(value))):
                out.append(f"`{section}.{key}` must be a colour or a slot")
    if isinstance(styles.get("logo"), dict) and styles["logo"].get("scaling") not in regions.SCALINGS:
        out.append(f"`logo.scaling` must be one of {', '.join(regions.SCALINGS)}")
    for key, allowed in WORDING.items():
        out += [f"`wording.{key}`{p}" for p in _placeholder_problems(styles["wording"].get(key), allowed, missing=" is missing")]
    out += [f"`text_runs.{key}` must be a mapping of text style" for key in TEXT_RUNS if not isinstance(styles["text_runs"].get(key), dict)]
    for section in ("heatmap", "chart"):
        if "low" in styles[section] or "high" in styles[section] or section == "heatmap":
            out += [f"`{section}.{key}` is missing" for key in ("low", "high", "nulls") if not styles[section].get(key)]
            if styles[section].get("nulls") and styles[section]["nulls"] not in NULL_STRATEGIES:
                out.append(f"`{section}.nulls` must be one of {', '.join(NULL_STRATEGIES)}")
    return out


def _object_problems(where: str, objects: object) -> list[str]:
    if not isinstance(objects, dict):
        return [f"`{where}` must be a mapping of Power BI object names"]
    out: list[str] = []
    for name, entries in objects.items():
        if not isinstance(entries, list) or not entries or any(not isinstance(e, dict) or not isinstance(e.get("properties"), dict) for e in entries):
            out.append(f"`{where}.{name}` must be a list of entries, each with `properties`")
        elif any("selector" in e and not isinstance(e["selector"], dict) for e in entries):
            out.append(f"`{where}.{name}`: a `selector` must be a mapping")
    return out


def _placeholder_problems(value: object, allowed: set[str], missing: str = " is missing") -> list[str]:
    if not isinstance(value, str) or not value:
        return [missing]
    try:
        parsed = [(f, spec, conv) for _, f, spec, conv in string.Formatter().parse(value) if f is not None]
    except ValueError:
        return [": unbalanced braces"]
    if any(not f for f, _, _ in parsed):
        return [": an empty {} placeholder"]
    if any(spec or conv for _, spec, conv in parsed):
        return [": a placeholder takes no format or conversion"]
    if {f for f, _, _ in parsed} - allowed:
        return [f" may use only {{{', '.join(sorted(allowed))}}}"]
    return []


def _colour(value: object) -> bool:
    return isinstance(value, str) and bool(COLOUR.match(value))


def _mode(value: object) -> bool:
    if isinstance(value, str) and value:
        return True
    if not isinstance(value, dict) or ("mode" in value) == ("visual" in value):
        return False
    named = value.get("mode", value.get("visual"))
    return (
        isinstance(named, str)
        and bool(named)
        and all(isinstance(value.get(part, {}), dict) for part in ("objects", "container"))
        and set(value) <= ({"mode", "objects"} if "mode" in value else {"visual", "objects", "container"})
    )


def _positive(value: object) -> bool:
    return _number(value) and value > 0


def _whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _texts(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _at(data: dict, path: str) -> object:
    node: object = data
    for part in path.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node
