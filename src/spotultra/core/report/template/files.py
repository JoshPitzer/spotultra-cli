import re

from .... import config
from .. import regions
from .. import theme as theming
from . import options, scalars

MESSAGES_PATH = ("messages", "core", "report.yaml")
SCHEMA_PATH = ("report", "theme.yaml")
VALUES_PATH = ("report", "template.yaml")
SPEC_KEYS_PATH = ("project", "spec-keys.yaml")
HEADERS_PATH = ("report", "headers.yaml")
SLOTS_PATH = ("report", "slots.yaml")


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["template"]


def _region_texts() -> dict:
    return config.data(*MESSAGES_PATH)["regions"]


def _named(group: str) -> set[str]:
    given = config.data(*SPEC_KEYS_PATH)["report.yaml"]
    return {given[name] for name in given[group]}


BRAND_KEYS = tuple(config.data(*SCHEMA_PATH)["brand_keys"])
FONT_NUMBERS = tuple(config.data(*SCHEMA_PATH)["font_numbers"])
FONT_POINTS = re.compile(config.data(*VALUES_PATH)["patterns"]["font_points"])
FONT_RUNS = tuple(config.data(*SCHEMA_PATH)["font_runs"])
COMMON_KEYS = _named("common_visual_keys")
RESERVED_KINDS = _named("reserved_kinds")
VISUAL_ENTRY_KEYS = tuple(config.data(*SCHEMA_PATH)["visual_entry_keys"])


def theme_problems(theme: dict) -> list[str]:
    texts = _texts()
    out: list[str] = []
    if not isinstance(theme.get("data_colors"), list) or not theme["data_colors"]:
        out.append(texts["theme_data_colors"])
    for key in ("colors", "fonts", "brand"):
        if not isinstance(theme.get(key), dict):
            out.append(_region_texts()["mapping"].format(where=key))
    if out:
        return out
    out += [texts["brand_key"].format(key=key, keys=config.listed(BRAND_KEYS)) for key in theme["brand"] if key not in BRAND_KEYS]
    if not isinstance(theme["brand"].get("company"), str):
        out.append(texts["theme_company"])
    if not (isinstance(theme["brand"].get("logo"), str) and theme["brand"]["logo"]):
        out.append(texts["theme_logo"])
    if not (scalars.whole(theme["brand"].get("logo_width")) and theme["brand"]["logo_width"] > 0):
        out.append(texts["theme_logo_width"])
    if not isinstance(theme.get("name"), str) or not re.match(config.data(*VALUES_PATH)["patterns"]["theme_name"], theme["name"]):
        out.append(texts["name"])
    for key in ("family", "family_semibold"):
        if not isinstance(theme["fonts"].get(key), str) or not theme["fonts"][key]:
            out.append(texts["theme_font_family"].format(key=key))
    out += [texts["theme_font_number"].format(key=key) for key in FONT_NUMBERS if not scalars.positive(theme["fonts"].get(key))]
    out += [
        texts["theme_font_run"].format(key=key)
        for key in FONT_RUNS
        if not (isinstance(theme["fonts"].get(key), str) and FONT_POINTS.match(theme["fonts"][key]))
    ]
    out += [
        texts["theme_font_other"].format(key=key)
        for key, value in theme["fonts"].items()
        if key not in ("family", "family_semibold", *FONT_NUMBERS, *FONT_RUNS)
        and not scalars.positive(value)
        and not (isinstance(value, str) and FONT_POINTS.match(value))
    ]
    out += [texts["theme_colour"].format(key=key) for key, value in theme["colors"].items() if not scalars.colour(value)]
    if any(not scalars.colour(value) for value in theme["data_colors"]):
        out.append(texts["theme_data_colours"])
    return out


def visual_entry_problems(visuals: object) -> list[str]:
    texts = _texts()
    if not isinstance(visuals, dict) or not visuals:
        return [texts["visual_kinds"]]
    out: list[str] = []
    given = config.data(*SPEC_KEYS_PATH)["report.yaml"]
    text_keys = (given["text_box"], given["text_box_body"])
    role_keys = {k for e in visuals.values() if isinstance(e, dict) and isinstance(e.get("roles"), dict) for k in e["roles"]}
    option_names = {option for entry in visuals.values() if isinstance(entry, dict) for option in options.visual_options(entry)}
    for name, entry in visuals.items():
        if not isinstance(name, str) or not name:
            out.append(texts["visual_name"])
            continue
        if name in COMMON_KEYS or name in RESERVED_KINDS or name in role_keys or name in option_names:
            out.append(texts["visual_kind"].format(name=name))
            continue
        if not isinstance(entry, dict):
            out.append(_region_texts()["mapping"].format(where=name))
            continue
        out += [texts["visual_key"].format(name=name, key=key) for key in entry if key not in VISUAL_ENTRY_KEYS]
        roles_here = set(entry["roles"]) if isinstance(entry.get("roles"), dict) else set()
        out += [texts["role_key"].format(name=name, key=key) for key in roles_here if key in COMMON_KEYS or key in option_names or key in text_keys]
        for option in entry.get("options") if isinstance(entry.get("options"), list) else []:
            if option not in options.KNOWN_OPTIONS:
                out.append(texts["option"].format(name=name, option=option, options=config.listed(options.KNOWN_OPTIONS)))
            elif entry.get("style") != config.data(*SLOTS_PATH)["visual_kinds"]["grid"]:
                out.append(texts["visual_option_grid"].format(name=name, option=option))
            elif option in roles_here or option in COMMON_KEYS:
                out.append(texts["visual_option_collides"].format(name=name, option=option))
        if not isinstance(entry.get("visual"), str) or not entry["visual"]:
            out.append(texts["visual_type"].format(name=name))
        if entry.get("style") not in options.VISUAL_STYLES:
            out.append(texts["visual_style"].format(name=name, styles=config.listed(options.VISUAL_STYLES)))
        roles = entry.get("roles")
        if not isinstance(roles, dict) or not roles or not scalars.texts(list(roles)) or not scalars.texts(list(roles.values())):
            out.append(texts["visual_roles"].format(name=name))
        if "options" in entry and not scalars.texts(entry["options"]):
            out.append(texts["visual_options"].format(name=name))
        out += [texts["visual_flag"].format(name=name, key=key) for key in ("axis", "labels") if key in entry and not isinstance(entry[key], bool)]
    return out


def asset_problems(values: dict, assets: dict) -> list[tuple[str, str]]:
    texts, image = _texts(), config.data(*HEADERS_PATH)["item_kinds"]["image"]
    named = (
        ("theme", texts["where_logo"], values["brand"]["logo"]),
        ("layout", texts["where_background_image"], values["layout"]["canvas"]["background"]["image"]),
    )
    named = [
        *named,
        *(
            ("layout", texts["where_selected_asset"].format(index=index), slot["navigation"]["selected_asset"])
            for index, slot in enumerate(values["layout"].get("slots") or [])
            if slot.get("navigation", {}).get("selected_asset")
        ),
        *(
            ("layout", texts["where_header_asset"].format(index=index, id=child["id"]), child["asset"])
            for index, slot in enumerate(values["layout"].get("slots") or [])
            for child in slot.get("header", {}).get("items", [])
            if child.get("kind") == image
        ),
    ]
    known = config.listed(sorted(assets)) or texts["no_assets"]
    return [(kind, texts["asset"].format(where=where, name=name, known=known)) for kind, where, name in named if name != regions.NONE and name not in assets]


def background_problems(values: dict) -> list[str]:
    texts = _texts()
    missing: list[str] = []
    for name, region in regions.Layout(values["layout"]).bands():
        if region["background"] != regions.NONE:
            filled = theming.fill_value({"background": region["background"]}, values, _region_texts()["region_path"].format(name=name), missing)
            if not missing and not scalars.colour(filled["background"]):
                missing.append(texts["region_background"].format(name=name, background=region["background"]))
    return missing
