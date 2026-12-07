from copy import deepcopy
from pathlib import Path

import yaml

from ..... import config, datafiles, yamltext
from .....core.catalog import layout as catalog_layout
from .....core.report import slots
from .....core.report.fields import Fields
from .....core.report.layout import Box
from .....core.report.theme import Theme
from .....core.report.visuals.factory import VisualFactory
from .....errors import ProjectError
from .....exchange import layout
from ..library import selection
from ..library.catalog import Catalog

STAND_INS_FILE = catalog_layout.STAND_INS_FILE


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["templates"]


def _roles() -> dict:
    return config.data(*datafiles.REPORT_SLOTS)["roles"]


def template_library(template: dict, bound: Catalog) -> dict:
    library = deepcopy(template)
    library["visuals"] = bound.registry
    library["visual_authoring"] = bound.visual_authoring
    rules = bound.model_rules
    library["rules"] = {**library["rules"], **{section: rules[section] for section in config.data(*datafiles.REPORT_THEME)["model_rule_sections"]}}
    library["rules"]["slicers"]["modes"] = bound.modes
    report_defaults = bound.report_defaults
    if not library["layout"].get("slots") and "allow_card_tooltip_projections" in report_defaults:
        allow_tooltips = report_defaults["allow_card_tooltip_projections"]
        if not isinstance(allow_tooltips, bool):
            raise ProjectError(_messages()["preview"]["card_tooltips"])
        if not allow_tooltips:
            library["rules"]["behaviour"]["charts_show_card_tooltips"] = False
    library["assets"] = {**library.get("assets", {}), **bound.assets}
    library["asset_types"] = bound.asset_types
    library["catalog_defaults"] = bound.render_defaults
    library["catalog_components"] = bound.components
    library["catalog_bookmarks"] = report_defaults.get("bookmarks", [])
    return library


def slicer_style(style: dict, rules: dict) -> dict:
    if style.get("mode"):
        return style
    configured = rules["slicers"]
    return {
        **style,
        "mode": configured["date"] if style.get("field_type") == config.data(*datafiles.REPORT_SLOTS)["field_types"]["date"] else configured["default"],
    }


def composed(pool: dict, held: list[slots.Slot], bound: Catalog, rules: dict | None = None, registry: dict | None = None) -> dict:
    if not isinstance(bound, Catalog):
        raise ProjectError(_messages()["preview"]["not_catalog"])
    rules = rules or bound.model_rules
    roles, numbered = _roles(), layout.names()["template_preview"]["page_number"]
    pages = []
    configured = pool["pages"]
    navigation_count = len(slots.of(held, roles["navigation"]))
    page_count = max(len(configured), navigation_count)
    names = set()
    for index in range(page_count):
        page = {key: configured[index % len(configured)][key] for key in ("name", "subtitle") if key in configured[index % len(configured)]}
        base, suffix = str(page["name"]), index // len(configured) + 1
        name = base if suffix == 1 else numbered.format(base=base, suffix=suffix)
        while name in names:
            suffix += 1
            name = numbered.format(base=base, suffix=suffix)
        names.add(name)
        page["name"] = name
        if slots.of(held, roles["subtitle"]) and not page.get("subtitle"):
            page["subtitle"] = bound.summary()[layout.names()["template_library"]["summary"]["model_name"]]
        content = {}
        for role, key in slots.PAGE_KEYS.items():
            places = slots.of(held, role)
            if role == roles["visual"]:
                content[key] = [selection.visual(bound, slot, index * len(places) + offset) for offset, slot in enumerate(places)]
            elif role == roles["figure"]:
                content[key] = [selection.figure(bound, slot, index * len(places) + offset) for offset, slot in enumerate(places)]
            else:
                modes = bound.modes
                content[key] = [
                    selection.slicer(bound, slots.Slot(slot.role, slot.box, slicer=slicer_style(slot.slicer, rules)), modes, offset)
                    for offset, slot in enumerate(places)
                ]
        pages.append({**page, **content})
    return {"name": pool["name"], "pages": pages}


def gallery(model, bound: Catalog, library: dict, component: str | None = None) -> dict:
    names = layout.names()
    keys, preview = names["template_library"], names["template_preview"]
    separator = keys["section_separator"]
    summary = bound.summary()
    if component:
        entries = [bound.describe(component)]
    else:
        entries = [bound.describe(f"visuals{separator}{identity}") for identity in summary[keys["summary"]["visual_ids"]]]
        entries = [entry for entry in entries if entry.get("default")]
        natives = {entry["native"] for entry in entries}
        entries += [bound.describe(f"components{separator}{identity}") for identity, entry in bound.components.items() if entry["native"] not in natives]
    factory = VisualFactory(
        Theme.from_data(library["theme"], library["layout"], None, library["power-bi-theme"], library["styles"]),
        Fields(model),
        library["visuals"],
        library["rules"],
        visual_authoring=library["visual_authoring"],
    )
    role, visual_type = _roles()["visual"], config.data(*datafiles.FORMATS_PBIR)["visual_config"]["visual_type"]
    pages = []
    for entry in entries:
        identity, section = entry["id"], entry[keys["entry"]["section"]]
        if section == "visuals":
            slot = slots.Slot(role, Box(0, 0, 1, 1), visual={"visual": identity, "kind": bound.registry[identity]["style"], "preview_component": identity})
            visual = selection.visual(bound, slot)
        elif section == "components":
            visual = {"catalog_component": identity}
        else:
            definition = entry["definition"]
            native, filters = (factory.card(definition, preview["gallery_card_width"]), []) if section == "figures" else factory.slicer(definition)
            key = f"{section}{separator}{identity}"
            library["catalog_components"][key] = {"id": key, "native": native[visual_type], "definition": native, "filters": filters}
            visual = {"catalog_component": key}
        pages.append({"name": preview["gallery_page"].format(section=section, identity=identity), "visuals": [visual]})
    return {"name": preview["gallery_report"], "pages": pages}


def stand_ins(path: Path) -> dict:
    try:
        pool = yamltext.read(path)
    except (OSError, yaml.YAMLError) as e:
        raise ProjectError(_messages()["assignments"]["not_yaml"].format(path=path, error=e)) from None
    if (
        not isinstance(pool, dict)
        or not pool.get("name")
        or not isinstance(pool.get("pages"), list)
        or not pool["pages"]
        or any(not isinstance(page, dict) or not page.get("name") for page in pool["pages"])
    ):
        raise ProjectError(_messages()["preview"]["stand_ins"].format(path=path))
    return pool
