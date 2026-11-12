import json
import re
from pathlib import Path

from ...errors import SpecError
from .. import specyaml, storage
from ..model.semantic import Model
from . import pbir, regions
from .fields import Fields, field_list
from .page import context as page_context
from .page import keys as spec_keys
from .page.page_writer import PageWriter
from .regions import Layout
from .theme import Theme
from .visuals.factory import VisualFactory

NULL_MODEL_ID = "00000000-0000-0000-0000-000000000000"
_CARRIED = ("subtitle", "headline", "filters", "slicers", "figures", "strip", "hidden", "controls", "headers")


def load(path: Path) -> dict:
    spec = specyaml.load(Path(path)) or {}
    if not isinstance(spec, dict) or not spec.get("pages"):
        raise SpecError(f"{path}: needs `pages`")
    errors = specyaml.Errors(path)
    for key in spec_keys.unknown(spec, spec_keys.REPORT_KEYS):
        errors.add(spec, key, f"unknown report key {key}; report keys are {', '.join(sorted(spec_keys.REPORT_KEYS))}" + spec_keys.gone(key))
    errors.check()
    return spec


def write(
    spec: dict,
    model: Model,
    out_dir: Path,
    library: dict,
    data_source: str,
    model_id: str | None = None,
    spec_path: Path | None = None,
    override: dict | None = None,
    outline: bool = False,
    palette_members: dict | None = None,
) -> dict:
    theme = Theme.from_data(library["theme"], library["layout"], override, library["power-bi-theme"], library["styles"])
    frames = Layout(theme.layout)
    factory = VisualFactory(
        theme,
        Fields(model),
        library["visuals"],
        library.get("rules"),
        palette_members=palette_members,
        catalog_defaults=library.get("catalog_defaults"),
        catalog_components=library.get("catalog_components"),
        visual_authoring=library.get("visual_authoring"),
    )
    banner = {"measure": spec["banner"]} if isinstance(spec.get("banner"), str) else spec.get("banner")
    destination = storage.child_path(out_dir, spec.get("name", model.name), ".Report")
    with storage.staged_directory(destination) as root:
        _write_static(
            root,
            theme,
            model,
            data_source,
            model_id or NULL_MODEL_ID,
            factory.rule("behaviour")["report"],
            library.get("assets") or {},
            library.get("asset_types") or {},
        )
        pages_dir = root / "definition" / "pages"
        errors = specyaml.Errors(spec_path)
        pages = [(i, p) for i, p in enumerate(spec["pages"]) if isinstance(p, dict) and p.get("name")]
        for i, p in enumerate(spec["pages"]):
            if not isinstance(p, dict) or not p.get("name"):
                errors.add(spec["pages"], i, "each page needs `name`")
        context = page_context.Context({p["name"]: _page_id(i, p["name"]) for i, p in pages}, outline=outline)
        context.shown = {context.ids[p["name"]] for _, p in pages if not p.get("hidden")}
        for _, p in pages:
            for target in field_list(p.get("open") or []):
                context.openers.setdefault(str(target), p["name"])
        wording = theme.style("wording")
        order, count = [], 0
        for i, page_spec in pages:
            page_id = _page_id(i, page_spec["name"])
            tip_id = f"{page_id}_tip" if page_spec.get("tooltip") else None
            page, containers, leftover = PageWriter(page_id, page_spec, factory, banner, errors, spec, context, frames.frame(), tip_id).build()
            count += _emit(pages_dir, page_id, page, containers, order)
            if tip_id:
                tip_spec = _tooltip_spec(page_spec, str(wording["tooltip_page"]), errors)
                tip, tip_containers, _ = PageWriter(tip_id, tip_spec, factory, None, errors, spec, context, frames.tooltip_frame()).build()
                count += _emit(pages_dir, tip_id, tip, tip_containers, order)
            n = 2
            while leftover:
                more = {
                    **{k: page_spec[k] for k in _CARRIED if k in page_spec},
                    "name": str(wording["overflow_page"]).format(name=page_spec["name"], n=n),
                    "visuals": leftover,
                }
                page, containers, leftover = PageWriter(f"{page_id}_{n}", more, factory, banner, errors, spec, context, frames.frame(), tip_id).build()
                count += _emit(pages_dir, f"{page_id}_{n}", page, containers, order)
                n += 1
        for item in library.get("catalog_bookmarks") or []:
            target = order[item["page"] % len(order)]
            bookmark = pbir.bookmark(item["name"], item["displayName"], target, [], [])
            bookmark["options"]["suppressActiveSection"] = False
            context.bookmarks.append(bookmark)
        known_bookmarks = {bookmark["name"] for bookmark in context.bookmarks}
        for identity, target in context.control_bookmarks:
            if target not in known_bookmarks:
                errors.messages.append(f"control {identity!r} targets unknown bookmark {target!r}")
        errors.check()
        _json(pages_dir / "pages.json", {"$schema": f"{pbir.SCHEMA}/pagesMetadata/1.0.0/schema.json", "pageOrder": order, "activePageName": order[0]})
        for bookmark in context.bookmarks:
            _json(storage.child_path(root / "definition" / "bookmarks", bookmark["name"], ".bookmark.json"), bookmark)
        if context.bookmarks:
            items = [{"name": b["name"]} for b in context.bookmarks]
            _json(root / "definition" / "bookmarks" / "bookmarks.json", {"$schema": f"{pbir.SCHEMA}/bookmarksMetadata/1.0.0/schema.json", "items": items})
    return {
        "folder": destination,
        "pages": len(order),
        "visuals": count,
        "bookmarks": len(context.bookmarks),
        "warnings": list(dict.fromkeys(factory.notes)),
        "slot_visuals": context.slot_visuals,
    }


def _tooltip_spec(page_spec: dict, wording: str, errors: specyaml.Errors) -> dict:
    tooltip = page_spec["tooltip"]
    if not isinstance(tooltip, dict):
        errors.add(page_spec, "tooltip", f"page '{page_spec['name']}': `tooltip` holds `figures` and `visuals`, the hover page's content")
        return {"name": wording.format(name=page_spec["name"])}
    for key in spec_keys.unknown(tooltip, spec_keys.TOOLTIP_KEYS):
        errors.add(tooltip, key, f"page '{page_spec['name']}': `tooltip` holds `figures` and `visuals`, not {key}" + spec_keys.gone(key))
    return {"name": wording.format(name=page_spec["name"]), **{k: v for k, v in tooltip.items() if k in spec_keys.TOOLTIP_KEYS}}


def _page_id(index: int, name: str) -> str:
    return f"p{index + 1:02d}_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:30]


def _emit(pages_dir: Path, page_id: str, page: dict, containers: list[dict], order: list[str]) -> int:
    _json(pages_dir / page_id / "page.json", page)
    for c in containers:
        _json(pages_dir / page_id / "visuals" / c["name"] / "visual.json", c)
    order.append(page_id)
    return len(containers)


def _write_static(root: Path, theme: Theme, model: Model, data_source: str, model_id: str, report: dict, assets: dict, asset_types: dict | None = None) -> None:
    resources = root / "StaticResources" / "RegisteredResources"
    theme_path = storage.child_path(resources, theme.name, ".json")
    theme_file = theme_path.name
    _json(theme_path, theme.power_bi_theme() | {"name": theme_file})
    used = [name for name in (theme.brand["logo"], Layout(theme.layout).canvas["background"]["image"]) if name != regions.NONE]
    used.extend(slot.navigation["selected_asset"] for slot in Layout(theme.layout).slots if slot.navigation.get("selected_asset"))
    used.extend(item["asset"] for slot in Layout(theme.layout).slots for item in slot.header.get("items", []) if item.get("kind") == "image")
    asset_types = asset_types or {}
    used.extend(asset_types)
    items = [{"name": theme_file, "path": theme_file, "type": "CustomTheme"}]
    for name in dict.fromkeys(used):
        if name not in assets:
            raise SpecError(f"the template references missing image asset {name!r}")
        storage.child_path(resources, name).write_bytes(assets[name])
        resource_type = asset_types.get(name, "Image")
        if resource_type not in ("Image", "ShapeMap"):
            raise SpecError(f"catalog resource {name!r} has unsupported type {resource_type!r}")
        items.append({"name": name, "path": name, "type": resource_type})
    connection = f"Data Source={data_source};Initial Catalog={model.name};semanticmodelid={model_id}"
    reference = {"connectionString": connection}
    _json(
        root / "definition.pbir",
        {"$schema": f"{pbir.SCHEMA}Properties/2.0.0/schema.json", "version": "4.0", "datasetReference": {"byConnection": reference}},
    )
    _json(root / "definition" / "version.json", {"$schema": f"{pbir.SCHEMA}/versionMetadata/1.0.0/schema.json", "version": "2.0.0"})
    _json(
        root / "definition" / "report.json",
        {
            "$schema": f"{pbir.SCHEMA}/report/1.0.0/schema.json",
            "layoutOptimization": "None",
            "themeCollection": {"customTheme": {"name": theme_file, "reportVersionAtImport": "5.59", "type": "RegisteredResources"}},
            "resourcePackages": [{"name": "RegisteredResources", "type": "RegisteredResources", "items": items}],
            "settings": {
                "useStylableVisualContainerHeader": bool(report["use_stylable_visual_container_header"]),
                "defaultDrillFilterOtherVisuals": bool(report["default_drill_filter_other_visuals"]),
                "allowChangeFilterTypes": bool(report["allow_change_filter_types"]),
            },
        },
    )


def _json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))
