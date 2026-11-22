import re

from .... import config
from .. import theme as theming
from . import objects as object_checks
from . import options, scalars

MESSAGES_PATH = ("messages", "core", "report.yaml")
CULTURE = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")
FRESHNESS_KEYS = ("name", "format", "folder", "description")
PRIOR_YEAR_WORDS = ("name", "description", "change_name", "change_description", "points_description")
REPORT_BEHAVIOURS = ("use_stylable_visual_container_header", "default_drill_filter_other_visuals", "allow_change_filter_types")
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
SYNC_KEYS = ("enabled", "field_changes", "filter_changes")


def rule_key_problems(rules: object, values: dict | None = None) -> list[str]:
    out = theming.rule_problems(rules)
    if out:
        return out
    out += [f"`{section}` is not a rules section the writer reads" for section in rules if section not in theming.RULE_SECTIONS]
    for section, keys in RULE_KEYS.items():
        out += [f"`{section}.{key}` is missing" for key in keys if rules[section].get(key) is None]
        out += [f"`{section}.{key}` is not a key of `{section}`" for key in rules[section] if key not in keys]
    if out:
        return out
    if scalars.number(rules["recency"]["gap_days"]) and rules["recency"]["gap_days"] < 0:
        out.append("`recency.gap_days` must not be below zero")
    out += [
        f"`limits.{key}` must be a whole number of one or more"
        for key in ("views", "strip_min", "strip_max")
        if not (scalars.whole(rules["limits"][key]) and rules["limits"][key] >= 1)
    ]
    if not isinstance(rules["limits"]["label_fit"], bool):
        out.append("`limits.label_fit` must be true or false")
    if (
        scalars.whole(rules["limits"]["strip_min"])
        and scalars.whole(rules["limits"]["strip_max"])
        and rules["limits"]["strip_min"] > rules["limits"]["strip_max"]
    ):
        out.append("`limits.strip_min` must not exceed `limits.strip_max`")
    if not scalars.whole(rules["limits"]["reference_labels"]) or rules["limits"]["reference_labels"] < 0:
        out.append("`limits.reference_labels` must be a whole number, zero or more")
    out += [
        f"`{k}` must be a number" for k in ("grid_cost.min_columns", "grid_cost.min_tables", "recency.gap_days") if not scalars.number(scalars.at(rules, k))
    ]
    if not scalars.texts(rules["card_zero"]["functions"]) or not rules["card_zero"]["functions"]:
        out.append("`card_zero.functions` must be a list of DAX function names, at least one")
    if not isinstance(rules["card_zero"]["suffix"], str) or not rules["card_zero"]["suffix"].strip():
        out.append("`card_zero.suffix` must be text")
    if rules["grid_cost"]["style"] not in options.VISUAL_STYLES:
        out.append(config.data(*MESSAGES_PATH)["template"]["grid_cost_style"].format(styles=config.listed(options.VISUAL_STYLES)))
    if not scalars.positive(rules["prior_year"]["points_scale"]):
        out.append("`prior_year.points_scale` must be a number above zero")
    if not scalars.positive(rules["verify"]["slow_seconds"]):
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
    out += [f"`draft.quarter_label`{p}" for p in object_checks.placeholder_problems(rules["draft"]["quarter_label"], {"year", "quarter"})]
    fresh = rules["draft"]["freshness"]
    if not isinstance(fresh, dict) or any(not isinstance(fresh.get(key), str) or not fresh[key] for key in FRESHNESS_KEYS):
        out.append(config.data(*MESSAGES_PATH)["template"]["freshness"].format(keys=config.listed(FRESHNESS_KEYS)))
    out += [f"`prior_year.{key}`{p}" for key in PRIOR_YEAR_WORDS for p in object_checks.placeholder_problems(rules["prior_year"][key], {"measure"})]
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
        or not scalars.texts(list(slicers["modes"]))
        or any(not scalars.mode(v) for v in slicers["modes"].values())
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
                    out += object_checks.object_problems(f"slicers.modes.{word}.{part}", chosen[part])
                    missing: list[str] = []
                    theming.fill_value(chosen[part], values or {}, f"slicers.modes.{word}.{part}", missing)
                    out += missing
        out += [
            config.data(*MESSAGES_PATH)["template"]["rule_slicer_mode"].format(key=key, modes=config.listed(slicers["modes"]))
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
        out.append(config.data(*MESSAGES_PATH)["template"]["slicers_sync"].format(keys=config.listed(SYNC_KEYS)))
    report = behaviour["report"]
    if not isinstance(report, dict) or any(not isinstance(report.get(key), bool) for key in REPORT_BEHAVIOURS):
        out.append(config.data(*MESSAGES_PATH)["template"]["report_behaviour"].format(keys=config.listed(REPORT_BEHAVIOURS)))
    return out
