import re

from .... import config
from .. import regions
from .. import theme as theming
from . import options, scalars

MESSAGES_PATH = ("messages", "core", "report.yaml")
BRAND_KEYS = ("company", "logo", "logo_width")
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
FONT_POINTS = re.compile(r"^\d+(\.\d+)?pt$")
FONT_RUNS = ("page_title", "company", "subtitle", "heading", "text")
COMMON_KEYS = {"sort", "filters", "width", "labels", "top", "reference", "subtitle"}
RESERVED_KINDS = {"text", "catalog_component"}
VISUAL_ENTRY_KEYS = ("visual", "style", "roles", "options", "labels", "axis")


def theme_problems(theme: dict) -> list[str]:
    out: list[str] = []
    if not isinstance(theme.get("data_colors"), list) or not theme["data_colors"]:
        out.append("`data_colors` must be a list of colours")
    for key in ("colors", "fonts", "brand"):
        if not isinstance(theme.get(key), dict):
            out.append(f"`{key}` must be a mapping")
    if out:
        return out
    out += [
        config.data(*MESSAGES_PATH)["template"]["brand_key"].format(key=key, keys=config.listed(BRAND_KEYS)) for key in theme["brand"] if key not in BRAND_KEYS
    ]
    if not isinstance(theme["brand"].get("company"), str):
        out.append("`brand.company` must be text, empty for none")
    if not (isinstance(theme["brand"].get("logo"), str) and theme["brand"]["logo"]):
        out.append("`brand.logo` must be none or the name of an image in the template's assets folder")
    if not (scalars.whole(theme["brand"].get("logo_width")) and theme["brand"]["logo_width"] > 0):
        out.append("`brand.logo_width` must be a whole number above zero")
    if not isinstance(theme.get("name"), str) or not re.match(r"^[A-Za-z0-9 _-]+$", theme["name"]):
        out.append("`name` must be letters, digits, spaces, _ or - (it names the theme file)")
    for key in ("family", "family_semibold"):
        if not isinstance(theme["fonts"].get(key), str) or not theme["fonts"][key]:
            out.append(f"`fonts.{key}` must be a font family as text")
    out += [f"`fonts.{key}` must be a number above zero (a visual property)" for key in FONT_NUMBERS if not scalars.positive(theme["fonts"].get(key))]
    out += [
        f"`fonts.{key}` must be points such as 9pt (a text run)"
        for key in FONT_RUNS
        if not (isinstance(theme["fonts"].get(key), str) and FONT_POINTS.match(theme["fonts"][key]))
    ]
    out += [
        f"`fonts.{key}` must be a number (visual properties) or points such as 9pt (text runs)"
        for key, value in theme["fonts"].items()
        if key not in ("family", "family_semibold", *FONT_NUMBERS, *FONT_RUNS)
        and not scalars.positive(value)
        and not (isinstance(value, str) and FONT_POINTS.match(value))
    ]
    out += [f"`colors.{key}` must be a colour such as #1B8CF5" for key, value in theme["colors"].items() if not scalars.colour(value)]
    if any(not scalars.colour(value) for value in theme["data_colors"]):
        out.append("`data_colors` must be colours such as #1B8CF5")
    return out


def visual_entry_problems(visuals: object) -> list[str]:
    if not isinstance(visuals, dict) or not visuals:
        return ["must be a mapping of visual kinds"]
    out: list[str] = []
    role_keys = {k for e in visuals.values() if isinstance(e, dict) and isinstance(e.get("roles"), dict) for k in e["roles"]}
    option_names = {option for entry in visuals.values() if isinstance(entry, dict) for option in options.visual_options(entry)}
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
            if option not in options.KNOWN_OPTIONS:
                out.append(config.data(*MESSAGES_PATH)["template"]["option"].format(name=name, option=option, options=config.listed(options.KNOWN_OPTIONS)))
            elif entry.get("style") != "grid":
                out.append(f"`{name}.options`: `{option}` applies to the grid style only")
            elif option in roles_here or option in COMMON_KEYS:
                out.append(f"`{name}.options`: `{option}` collides with a field key or a key every visual takes")
        if not isinstance(entry.get("visual"), str) or not entry["visual"]:
            out.append(f"`{name}.visual` must be a Power BI visual type as text")
        if entry.get("style") not in options.VISUAL_STYLES:
            out.append(config.data(*MESSAGES_PATH)["template"]["visual_style"].format(name=name, styles=config.listed(options.VISUAL_STYLES)))
        roles = entry.get("roles")
        if not isinstance(roles, dict) or not roles or not scalars.texts(list(roles)) or not scalars.texts(list(roles.values())):
            out.append(f"`{name}.roles` must map report.yaml keys to Power BI roles, both text")
        if "options" in entry and not scalars.texts(entry["options"]):
            out.append(f"`{name}.options` must be a list of option names")
        out += [f"`{name}.{key}` must be true or false" for key in ("axis", "labels") if key in entry and not isinstance(entry[key], bool)]
    return out


def asset_problems(values: dict, assets: dict) -> list[tuple[str, str]]:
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
    texts = config.data(*MESSAGES_PATH)["template"]
    known = config.listed(sorted(assets)) or texts["no_assets"]
    return [(kind, texts["asset"].format(where=where, name=name, known=known)) for kind, where, name in named if name != regions.NONE and name not in assets]


def background_problems(values: dict) -> list[str]:
    missing: list[str] = []
    for name, region in regions.Layout(values["layout"]).bands():
        if region["background"] != regions.NONE:
            filled = theming.fill_value({"background": region["background"]}, values, f"regions.{name}", missing)
            if not missing and not scalars.colour(filled["background"]):
                missing.append(f"regions.{name}.background: `{region['background']}` is not a colour")
    return missing
