import re

from .... import config, datafiles
from .. import theme as theming
from . import objects as object_checks
from . import options, scalars


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_REPORT)["template"]


CULTURE = re.compile(config.data(*datafiles.REPORT_TEMPLATE)["patterns"]["culture"])
FRESHNESS_KEYS = tuple(config.data(*datafiles.REPORT_THEME)["freshness_keys"])
PRIOR_YEAR_WORDS = tuple(config.data(*datafiles.REPORT_THEME)["prior_year_words"])
REPORT_BEHAVIOURS = tuple(config.data(*datafiles.REPORT_THEME)["report_behaviours"])
RULE_KEYS = {section: tuple(keys) for section, keys in config.data(*datafiles.REPORT_THEME)["rule_keys"].items()}
SYNC_KEYS = tuple(config.data(*datafiles.REPORT_THEME)["sync_keys"])


def rule_key_problems(rules: object, values: dict | None = None) -> list[str]:
    out = theming.rule_problems(rules)
    if out:
        return out
    texts, missing_key = _texts(), config.data(*datafiles.MESSAGES_CORE_REPORT)["regions"]["key_missing"]
    out += [texts["rule_section"].format(section=section) for section in rules if section not in theming.RULE_SECTIONS]
    for section, keys in RULE_KEYS.items():
        out += [missing_key.format(where=section, key=key) for key in keys if rules[section].get(key) is None]
        out += [texts["rule_key"].format(section=section, key=key) for key in rules[section] if key not in keys]
    if out:
        return out
    _limit_problems(rules, texts, out)
    _wording_problems(rules, texts, out)
    _format_problems(rules, texts, out)
    _slicer_mode_problems(rules, texts, values, out)
    behaviour = rules["behaviour"]
    out += [
        texts["rule_behaviour"].format(key=key)
        for key in ("buttons_filter_other_visuals", "charts_show_card_tooltips", "charts_value_gradient", "visual_titles")
        if not isinstance(behaviour[key], bool)
    ]
    sync = behaviour["slicers_sync"]
    if not isinstance(sync, dict) or any(not isinstance(sync.get(key), bool) for key in SYNC_KEYS):
        out.append(texts["slicers_sync"].format(keys=config.listed(SYNC_KEYS)))
    report = behaviour["report"]
    if not isinstance(report, dict) or any(not isinstance(report.get(key), bool) for key in REPORT_BEHAVIOURS):
        out.append(texts["report_behaviour"].format(keys=config.listed(REPORT_BEHAVIOURS)))
    return out


def _limit_problems(rules: dict, texts: dict, out: list[str]) -> None:
    if scalars.number(rules["recency"]["gap_days"]) and rules["recency"]["gap_days"] < 0:
        out.append(texts["rule_gap_days"])
    out += [
        texts["rule_limit"].format(key=key)
        for key in ("views", "strip_min", "strip_max")
        if not (scalars.whole(rules["limits"][key]) and rules["limits"][key] >= 1)
    ]
    if not isinstance(rules["limits"]["label_fit"], bool):
        out.append(texts["rule_label_fit"])
    if (
        scalars.whole(rules["limits"]["strip_min"])
        and scalars.whole(rules["limits"]["strip_max"])
        and rules["limits"]["strip_min"] > rules["limits"]["strip_max"]
    ):
        out.append(texts["rule_strip"])
    if not scalars.whole(rules["limits"]["reference_labels"]) or rules["limits"]["reference_labels"] < 0:
        out.append(texts["rule_reference_labels"])
    out += [
        texts["rule_number"].format(key=k)
        for k in ("grid_cost.min_columns", "grid_cost.min_tables", "recency.gap_days")
        if not scalars.number(scalars.at(rules, k))
    ]
    if not scalars.texts(rules["card_zero"]["functions"]) or not rules["card_zero"]["functions"]:
        out.append(texts["rule_functions"])
    if not isinstance(rules["card_zero"]["suffix"], str) or not rules["card_zero"]["suffix"].strip():
        out.append(texts["rule_suffix"])
    if rules["grid_cost"]["style"] not in options.VISUAL_STYLES:
        out.append(texts["grid_cost_style"].format(styles=config.listed(options.VISUAL_STYLES)))
    if not scalars.positive(rules["prior_year"]["points_scale"]):
        out.append(texts["rule_points_scale"])
    if not scalars.positive(rules["verify"]["slow_seconds"]):
        out.append(texts["rule_slow_seconds"])


def _wording_problems(rules: dict, texts: dict, out: list[str]) -> None:
    out += [texts["rule_model_text"].format(key=key) for key in RULE_KEYS["model"] if not isinstance(rules["model"][key], str) or not rules["model"][key]]
    if rules["model"]["else_sort"] not in config.data(*datafiles.REPORT_TEMPLATE)["else_sorts"]:
        out.append(texts["rule_else_sort"])
    out += [
        texts["rule_draft_text"].format(key=key)
        for key in RULE_KEYS["draft"]
        if key not in ("freshness", "split_words") and (not isinstance(rules["draft"][key], str) or not rules["draft"][key])
    ]
    if not isinstance(rules["draft"]["split_words"], bool):
        out.append(texts["rule_split_words"])
    out += [texts["rule_quarter_label"].format(problem=p) for p in object_checks.placeholder_problems(rules["draft"]["quarter_label"], {"year", "quarter"})]
    fresh = rules["draft"]["freshness"]
    if not isinstance(fresh, dict) or any(not isinstance(fresh.get(key), str) or not fresh[key] for key in FRESHNESS_KEYS):
        out.append(texts["freshness"].format(keys=config.listed(FRESHNESS_KEYS)))
    out += [
        texts["rule_prior_year"].format(key=key, problem=p)
        for key in PRIOR_YEAR_WORDS
        for p in object_checks.placeholder_problems(rules["prior_year"][key], {"measure"})
    ]
    out += [
        texts["rule_measure"].format(key=key)
        for key in ("name", "change_name")
        if isinstance(rules["prior_year"][key], str) and "{measure}" not in rules["prior_year"][key]
    ]


def _format_problems(rules: dict, texts: dict, out: list[str]) -> None:
    if isinstance(rules["model"]["culture"], str) and not CULTURE.match(rules["model"]["culture"]):
        out.append(texts["rule_culture"])
    forbidden = config.data(*datafiles.REPORT_TEMPLATE)["draft_forbidden"]
    out += [
        texts["rule_draft_quote"].format(key=key)
        for key in RULE_KEYS["draft"]
        if key != "freshness" and isinstance(rules["draft"][key], str) and forbidden["quote"] in rules["draft"][key]
    ]
    out += [
        texts["rule_draft_brackets"].format(key=key)
        for key in ("date_table", "date_column")
        if isinstance(rules["draft"][key], str) and any(c in rules["draft"][key] for c in forbidden["brackets"])
    ]
    out += [
        texts["rule_prior_year_text"].format(key=key) for key in ("change_format", "points_format", "folder") if not isinstance(rules["prior_year"][key], str)
    ]
    if not isinstance(rules["formats"]["date"], str) or not rules["formats"]["date"]:
        out.append(texts["rule_date_format"])
    out += [texts["rule_labels"].format(key=key) for key in RULE_KEYS["labels"] if not isinstance(rules["labels"][key], bool)]


def _slicer_mode_problems(rules: dict, texts: dict, values: dict | None, out: list[str]) -> None:
    slicers = rules["slicers"]
    if (
        not isinstance(slicers["modes"], dict)
        or not slicers["modes"]
        or not scalars.texts(list(slicers["modes"]))
        or any(not scalars.mode(v) for v in slicers["modes"].values())
    ):
        out.append(texts["slicer_modes"])
    else:
        out += [texts["rule_mode_case"].format(word=w) for w in slicers["modes"] if w != w.lower()]
        for word, chosen in slicers["modes"].items():
            for part in ("objects", "container"):
                if isinstance(chosen, dict) and chosen.get(part):
                    where = texts["where_slicer_mode"].format(word=word, part=part)
                    out += object_checks.object_problems(where, chosen[part])
                    missing: list[str] = []
                    theming.fill_value(chosen[part], values or {}, where, missing)
                    out += missing
        out += [
            texts["rule_slicer_mode"].format(key=key, modes=config.listed(slicers["modes"]))
            for key in ("default", "date")
            if not isinstance(slicers[key], str) or slicers[key] not in slicers["modes"]
        ]
