import math
import re
import string
from dataclasses import dataclass, field

from ...errors import SpecError

SLOT = re.compile(r"^\{\{\s*([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*)\s*\}\}$")
RULE_SECTIONS = ("card_zero", "grid_cost", "recency", "labels", "slicers", "limits", "behaviour", "prior_year", "formats", "model", "draft", "verify")
COLOUR = re.compile(r"^#[0-9A-Fa-f]{6}$")
FONT_POINTS = re.compile(r"^\d+(\.\d+)?pt$")
THEME_KEYS = ("name", "data_colors", "colors", "fonts", "layout")
COMMON_KEYS = {"sort", "filters", "width", "labels", "top", "reference", "subtitle"}
RESERVED_KINDS = {"text"}
FONT_RUNS = ("page_title", "subtitle", "heading", "text")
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
    power_bi: dict = field(default_factory=dict)
    styles: dict = field(default_factory=dict)

    @classmethod
    def from_data(cls, base: dict, override: dict | None = None, power_bi: dict | None = None, styles: dict | None = None) -> "Theme":
        data = merged(base, override)
        return cls(data["name"], data["data_colors"], data["colors"], data["fonts"], data["layout"], power_bi or {}, styles or {})

    def style(self, kind: str) -> dict:
        section = self.styles.get(kind)
        if not isinstance(section, dict):
            raise SpecError(f"styles.yaml has no `{kind}` section")
        return fill(section, self.values())

    def color(self, key: str) -> str:
        return self.colors[key]

    def font(self, key: str):
        return self.fonts[key]

    def size(self, key: str) -> int:
        return int(self.layout[key])

    def ratio(self, key: str) -> float:
        return float(self.layout[key])

    @property
    def fit(self) -> dict:
        return self.layout["fit"]

    def row_height(self, kind: str) -> int:
        return int(self.layout["row_heights"][kind])

    def tooltip_row_height(self, kind: str) -> int:
        return int(self.layout["tooltip_row_heights"][kind])

    def values(self) -> dict:
        return {"name": self.name, "data_colors": self.data_colors, "colors": self.colors, "fonts": self.fonts, "layout": self.layout}

    def power_bi_theme(self) -> dict:
        return fill(self.power_bi, self.values())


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


LAYOUT_SIZES = (
    "width",
    "height",
    "margin",
    "gap",
    "header_height",
    "slicer_height",
    "slicer_width",
    "inline_slicers",
    "footer_height",
    "headline_height",
    "button_width",
    "view_button_height",
    "card_min_width",
    "card_context_height",
    "radius",
    "subtitle_chars",
    "page_budget",
    "visual_budget",
    "grid",
    "top",
    "title_inset",
    "tooltip_margin",
    "tooltip_gap",
    "tooltip_top",
    "columns",
    "band_padding",
)
LAYOUT_RATIOS = ("row_fill_min",)
LAYOUT_KEYS = (*LAYOUT_SIZES, *LAYOUT_RATIOS, "columns", "tooltip_size", "row_heights", "tooltip_row_heights", "fit")
ARRANGEMENT = {"slicers": ("header", "row"), "navigation": ("none", "header"), "cards": ("panels", "band")}
VISUAL_ENTRY_KEYS = ("visual", "style", "roles", "options", "labels", "axis")
KNOWN_OPTIONS = ("heatmap", "databars")
SECTION_KEYS = {"heatmap": ("objects", "low", "high", "nulls"), "chart": ("objects", "container", "low", "high", "nulls")}
TRANSFORMS = ("none", "upper", "lower")
POSITIVE_SIZES = ("width", "height", "grid", "card_min_width", "slicer_width", "header_height", "page_budget", "visual_budget", "subtitle_chars")
ROW_KINDS = ("slicers", "cards", "visuals")
FIT_NUMBERS = ("inner", "pt_px", "label_char", "value_char")
SAMPLE_KINDS = ("percent", "currency", "measure", "column")
UNIT_KEYS = ("currency_marker", "currency_word", "currency_scale", "other_scale")
ALL_UNIT_KEYS = (*UNIT_KEYS, "currency_signs", "currency_min_digits", "never_scale", "precision")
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
}
TEXT_RUNS = ("page_title", "page_subtitle", "heading", "lead", "body")
VISUAL_STYLES = ("chart", "grid", "plain")


def template_problems(template: dict, override: dict | None = None) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    theme = template.get("theme")
    if not isinstance(theme, dict):
        return [("theme", "must be a mapping")]
    found += [("theme", f"`{key}` is not a theme value; the theme holds {', '.join(THEME_KEYS)}") for key in theme if key not in THEME_KEYS]
    if override:
        found += [("theme", f"the override names no theme value `{key}`; the theme holds {', '.join(THEME_KEYS)}") for key in override if key not in THEME_KEYS]
    if found:
        return found
    theme = merged(theme, override)
    found += [("theme", p) for p in _theme_problems(theme)]
    found += [("visuals", p) for p in _visual_problems(template.get("visuals"))]
    found += [("rules", p) for p in _rule_key_problems(template.get("rules"), theme)]
    found += [("styles", p) for p in _style_key_problems(template.get("styles"))]
    if not any(kind == "theme" for kind, _ in found):
        found += [("power-bi-theme", p) for p in problems(template.get("power-bi-theme"), theme)]
        found += [("styles", p) for p in style_problems(template.get("styles"), theme)]
    return found


def _theme_problems(theme: dict) -> list[str]:
    out: list[str] = []
    if not isinstance(theme.get("data_colors"), list) or not theme["data_colors"]:
        out.append("`data_colors` must be a list of colours")
    for key in ("colors", "fonts", "layout"):
        if not isinstance(theme.get(key), dict):
            out.append(f"`{key}` must be a mapping")
    if out:
        return out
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
    layout = theme["layout"]
    out += [f"`layout.{key}` must be a whole number" for key in LAYOUT_SIZES if not _whole(layout.get(key))]
    if all(_whole(layout.get(k)) for k in ("columns", "width", "margin", "gap", "grid")) and layout["grid"] > 0:
        most = (layout["width"] - 2 * layout["margin"] + layout["gap"]) // (layout["grid"] + layout["gap"])
        if layout["columns"] > most:
            out.append(f"`layout.columns` must be at most {most}, so a column is at least one grid step wide")
    out += [f"`layout.{key}` must be one of {', '.join(words)}" for key, words in ARRANGEMENT.items() if layout.get(key) not in words]
    if layout.get("navigation") == "header" and layout.get("slicers") == "header":
        out.append("`layout.navigation` header needs `layout.slicers` row: the header band holds page buttons or slicers, not both")
    if _number(layout.get("row_fill_min")) and not 0 <= layout["row_fill_min"] <= 1:
        out.append("`layout.row_fill_min` must be between 0 and 1")
    out += [f"`layout.{key}` must be a number" for key in LAYOUT_RATIOS if not _number(layout.get(key))]
    out += [f"`layout.{key}` must not be below zero" for key in LAYOUT_SIZES if _number(layout.get(key)) and layout[key] < 0]
    out += [f"`layout.{key}` must be above zero" for key in POSITIVE_SIZES if _number(layout.get(key)) and not _positive(layout.get(key))]
    if not (isinstance(layout.get("tooltip_size"), list) and len(layout["tooltip_size"]) == 2 and all(_whole(v) and v > 0 for v in layout["tooltip_size"])):
        out.append("`layout.tooltip_size` must be [width, height], whole numbers above zero")
    for key in ("row_heights", "tooltip_row_heights"):
        rows = layout.get(key)
        if not isinstance(rows, dict) or any(not (_whole(rows.get(kind)) and rows[kind] > 0) for kind in ROW_KINDS):
            out.append(f"`layout.{key}` must give a whole number above zero for {', '.join(ROW_KINDS)}")
    fit = layout.get("fit")
    if not isinstance(fit, dict):
        return [*out, "`layout.fit` must be a mapping"]
    out += [f"`layout.fit.{key}` is not a fit value the writer reads" for key in fit if key not in (*FIT_NUMBERS, "samples", "units")]
    out += [f"`layout.fit.{key}` must be a number above zero" for key in FIT_NUMBERS if not _positive(fit.get(key))]
    samples, units = fit.get("samples"), fit.get("units")
    if not isinstance(samples, dict) or any(not samples.get(kind) for kind in SAMPLE_KINDS):
        out.append(f"`layout.fit.samples` must give a sample for {', '.join(SAMPLE_KINDS)}")
    if not isinstance(units, dict):
        out.append("`layout.fit.units` must be a mapping")
    else:
        out += [f"`layout.fit.units.{key}` is not a unit value the writer reads" for key in units if key not in ALL_UNIT_KEYS]
        out += [f"`layout.fit.units.{key}` is missing" for key in UNIT_KEYS if not units.get(key)]
        if _number(units.get("precision")) and not (_whole(units["precision"]) and units["precision"] >= 0):
            out.append("`layout.fit.units.precision` must be a whole number, zero or more")
        out += [
            f'`layout.fit.units.{key}` must be a whole number as text, such as "1000"'
            for key in ("currency_scale", "other_scale")
            if units.get(key) and not str(units[key]).isdigit()
        ]
        out += [f"`layout.fit.units.{key}` must be a number" for key in ("currency_min_digits", "precision") if not _number(units.get(key))]
        out += [f"`layout.fit.units.{key}` must be a list of text" for key in ("never_scale", "currency_signs") if not _texts(units.get(key))]
    return out


def _visual_problems(visuals: object) -> list[str]:
    if not isinstance(visuals, dict) or not visuals:
        return ["must be a mapping of visual kinds"]
    out: list[str] = []
    role_keys = {k for e in visuals.values() if isinstance(e, dict) and isinstance(e.get("roles"), dict) for k in e["roles"]}
    option_names = {o for e in visuals.values() if isinstance(e, dict) and isinstance(e.get("options"), list) for o in e["options"] if isinstance(o, str)}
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
        out.append("`slicers.modes` must map slicer words to Power BI modes: text, or {mode: text, objects: mapping}")
    else:
        out += [f"`slicers.modes` keys must be lower case: `{w}`" for w in slicers["modes"] if w != w.lower()]
        for word, chosen in slicers["modes"].items():
            if isinstance(chosen, dict) and chosen.get("objects"):
                out += _object_problems(f"slicers.modes.{word}.objects", chosen["objects"])
                missing: list[str] = []
                _fill(chosen["objects"], values or {}, f"slicers.modes.{word}.objects", missing)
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
        if isinstance(run, dict) and "transform" in run and run["transform"] not in TRANSFORMS:
            out.append(f"`text_runs.{key}.transform` must be one of {', '.join(TRANSFORMS)}")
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
    return (
        isinstance(value, dict)
        and isinstance(value.get("mode"), str)
        and bool(value["mode"])
        and isinstance(value.get("objects", {}), dict)
        and set(value) <= {"mode", "objects"}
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
