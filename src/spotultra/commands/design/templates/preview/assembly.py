from copy import deepcopy
from pathlib import Path

import yaml

from .....core.report import slots
from .....core.report.fields import Fields
from .....core.report.layout import Box
from .....core.report.theme import Theme
from .....core.report.visuals.factory import VisualFactory
from .....errors import ProjectError
from ..library import selection
from ..library.catalog import Catalog

STAND_INS_FILE = "stand-ins.yaml"
MODEL_SECTIONS = ("card_zero", "prior_year", "formats", "model", "draft")


def template_library(template: dict, bound: Catalog) -> dict:
    library = deepcopy(template)
    library["visuals"] = bound.registry
    library["visual_authoring"] = bound.visual_authoring
    rules = bound.model_rules
    library["rules"] = {**library["rules"], **{section: rules[section] for section in MODEL_SECTIONS}}
    library["rules"]["slicers"]["modes"] = bound.modes
    report_defaults = bound.report_defaults
    if not library["layout"].get("slots") and "allow_card_tooltip_projections" in report_defaults:
        allow_tooltips = report_defaults["allow_card_tooltip_projections"]
        if not isinstance(allow_tooltips, bool):
            raise ProjectError("preview report_defaults.allow_card_tooltip_projections must be true or false")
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
    return {**style, "mode": configured["date"] if style.get("field_type") == "date" else configured["default"]}


def composed(pool: dict, held: list[slots.Slot], bound: Catalog, rules: dict | None = None, registry: dict | None = None) -> dict:
    if not isinstance(bound, Catalog):
        raise ProjectError("template preview selects content from its installed prebound visual catalog")
    rules = rules or bound.model_rules
    pages = []
    configured = pool["pages"]
    navigation_count = len(slots.of(held, "navigation"))
    page_count = max(len(configured), navigation_count)
    names = set()
    for index in range(page_count):
        page = {key: configured[index % len(configured)][key] for key in ("name", "subtitle") if key in configured[index % len(configured)]}
        base, suffix = str(page["name"]), index // len(configured) + 1
        name = base if suffix == 1 else f"{base} {suffix}"
        while name in names:
            suffix += 1
            name = f"{base} {suffix}"
        names.add(name)
        page["name"] = name
        if slots.of(held, "subtitle") and not page.get("subtitle"):
            page["subtitle"] = bound.summary()["model_name"]
        content = {}
        for role, key in slots.PAGE_KEYS.items():
            places = slots.of(held, role)
            if role == "visual":
                content[key] = [selection.visual(bound, slot, index * len(places) + offset) for offset, slot in enumerate(places)]
            elif role == "figure":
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
    summary = bound.summary()
    if component:
        entries = [bound.describe(component)]
    else:
        entries = [bound.describe(f"visuals:{identity}") for identity in summary["visual_ids"]]
        entries = [entry for entry in entries if entry.get("default")]
        natives = {entry["native"] for entry in entries}
        entries += [bound.describe(f"components:{identity}") for identity, entry in bound.components.items() if entry["native"] not in natives]
    factory = VisualFactory(
        Theme.from_data(library["theme"], library["layout"], None, library["power-bi-theme"], library["styles"]),
        Fields(model),
        library["visuals"],
        library["rules"],
        visual_authoring=library["visual_authoring"],
    )
    pages = []
    for entry in entries:
        identity, section = entry["id"], entry["section"]
        if section == "visuals":
            slot = slots.Slot("visual", Box(0, 0, 1, 1), visual={"visual": identity, "kind": bound.registry[identity]["style"], "preview_component": identity})
            visual = selection.visual(bound, slot)
        elif section == "components":
            visual = {"catalog_component": identity}
        else:
            definition = entry["definition"]
            native = factory.card(definition, 1000) if section == "figures" else factory.slicer(definition)[0]
            key = f"{section}:{identity}"
            library["catalog_components"][key] = {"id": key, "native": native["visualType"], "definition": native}
            visual = {"catalog_component": key}
        pages.append({"name": f"{section}: {identity}", "visuals": [visual]})
    return {"name": "SpotUltra Template Preview Report", "pages": pages}


def stand_ins(path: Path) -> dict:
    try:
        pool = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise ProjectError(f"{path}: not readable as YAML: {e}") from None
    if (
        not isinstance(pool, dict)
        or not pool.get("name")
        or not isinstance(pool.get("pages"), list)
        or not pool["pages"]
        or any(not isinstance(page, dict) or not page.get("name") for page in pool["pages"])
    ):
        raise ProjectError(f"{path}: expected the preview report name and a nonempty pages list")
    return pool
