import json
import re
from pathlib import Path, PurePosixPath

from ... import config, datafiles, textfiles
from ...errors import SpecError
from .. import pbip, specyaml, storage
from ..model.semantic import Model
from . import pbir, regions
from .fields import Fields, field_list
from .page import context as page_context
from .page import keys as spec_keys
from .page.page_writer import PageWriter
from .regions import Layout
from .theme import Theme
from .visuals.factory import VisualFactory

REPORT_KIND = config.data(*datafiles.EXCHANGE_LAYOUT)["naming_kinds"]["report"]
NULL_MODEL_ID = config.data(*datafiles.REPORT_WRITER)["null_model_id"]


def _spec_keys() -> dict:
    return config.data(*datafiles.PROJECT_SPEC_KEYS)["report.yaml"]


def load(path: Path) -> dict:
    spec = specyaml.load(Path(path)) or {}
    if not isinstance(spec, dict) or not spec.get(_spec_keys()["pages"]):
        raise SpecError(config.data(*datafiles.MESSAGES_CORE_REPORT)["writer"]["pages"].format(path=path))
    errors = specyaml.Errors(path)
    for key in spec_keys.unknown(spec, spec_keys.REPORT_KEYS):
        message = config.data(*datafiles.MESSAGES_CORE_REPORT)["writer"]["report_key"].format(key=key, keys=", ".join(sorted(spec_keys.REPORT_KEYS)))
        errors.add(spec, key, message + spec_keys.gone(key))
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
    theme, frames, factory = _visual_factory(library, model, override, palette_members)
    vocab = pbir.names()
    files, marks, ids, given = vocab["files"], vocab["bookmark"], config.data(*datafiles.REPORT_WRITER)["page_ids"], _spec_keys()
    banner = {given["banner_measure"]: spec[given["banner"]]} if isinstance(spec.get(given["banner"]), str) else spec.get(given["banner"])
    out, root = storage.ItemFiles(), PurePosixPath()
    _write_static(
        out,
        theme,
        model,
        data_source,
        model_id or NULL_MODEL_ID,
        factory.rule("behaviour")["report"],
        library.get("assets") or {},
        library.get("asset_types") or {},
    )
    pages_dir, errors, name, pages, context = _page_plan(root, files, given, spec, spec_path, outline)
    order, count = _write_pages(out, pages, pages_dir, ids, given, name, theme, factory, banner, errors, spec, context, frames)
    _check_bookmarks(library, order, marks, context, errors)
    _write_listings(out, root, pages_dir, vocab, files, marks, order, context)
    destination = pbip.store(out_dir, REPORT_KIND, spec.get(given["name"], model.name), out)
    shown = config.data(*datafiles.EXCHANGE_LAYOUT)["result"]
    return _result(shown, destination, order, count, context, factory)


def _visual_factory(library: dict, model: Model, override: dict | None, palette_members: dict | None) -> tuple[Theme, Layout, VisualFactory]:
    theme = Theme.from_data(library["theme"], library["layout"], override, library["power-bi-theme"], library["styles"])
    frames = Layout(theme.layout)
    factory = VisualFactory(
        theme,
        Fields(model, ((library.get("rules") or {}).get("card_zero") or {}).get("suffix")),
        library["visuals"],
        library.get("rules"),
        palette_members=palette_members,
        catalog_defaults=library.get("catalog_defaults"),
        catalog_components=library.get("catalog_components"),
        visual_authoring=library.get("visual_authoring"),
    )
    return theme, frames, factory


def _page_plan(
    root: PurePosixPath, files: dict, given: dict, spec: dict, spec_path: Path | None, outline: bool
) -> tuple[PurePosixPath, specyaml.Errors, str, list, page_context.Context]:
    pages_dir = root / files["definition_folder"] / files["pages_folder"]
    errors = specyaml.Errors(spec_path)
    pages_key, name = given["pages"], given["page_name"]
    pages = [(i, p) for i, p in enumerate(spec[pages_key]) if isinstance(p, dict) and p.get(name)]
    for i, p in enumerate(spec[pages_key]):
        if not isinstance(p, dict) or not p.get(name):
            errors.add(spec[pages_key], i, config.data(*datafiles.MESSAGES_CORE_REPORT)["writer"]["page_name"])
    context = page_context.Context({p[name]: _page_id(i, p[name]) for i, p in pages}, outline=outline)
    context.shown = {context.ids[p[name]] for _, p in pages if not p.get(given["hidden"])}
    for _, p in pages:
        for target in field_list(p.get(given["open"]) or []):
            context.openers.setdefault(str(target), p[name])
    return pages_dir, errors, name, pages, context


def _write_pages(
    out: storage.ItemFiles,
    pages: list,
    pages_dir: PurePosixPath,
    ids: dict,
    given: dict,
    name: str,
    theme: Theme,
    factory: VisualFactory,
    banner: object,
    errors: specyaml.Errors,
    spec: dict,
    context: page_context.Context,
    frames: Layout,
) -> tuple[list[str], int]:
    wording = theme.style("wording")
    built = []
    for i, page_spec in pages:
        page_id = _page_id(i, page_spec[name])
        tip_id = pbir.bounded_object_id(ids["tooltip"].format(page_id=page_id)) if page_spec.get(given["tooltip"]) else None
        page, containers, leftover = PageWriter(page_id, page_spec, factory, banner, errors, spec, context, frames.frame(), tip_id).build()
        built.append((page_id, page, containers))
        if tip_id:
            tip_spec = _tooltip_spec(page_spec, str(wording["tooltip_page"]), errors)
            tip, tip_containers, _ = PageWriter(tip_id, tip_spec, factory, None, errors, spec, context, frames.tooltip_frame()).build()
            built.append((tip_id, tip, tip_containers))
        n = ids["first_overflow"]
        while leftover:
            more = {
                **{k: page_spec[k] for k in (given[name] for name in given["carried"]) if k in page_spec},
                name: str(wording["overflow_page"]).format(name=page_spec[name], n=n),
                given["visuals"]: leftover,
            }
            overflow_id = pbir.bounded_object_id(ids["overflow"].format(page_id=page_id, number=n))
            page, containers, leftover = PageWriter(overflow_id, more, factory, banner, errors, spec, context, frames.frame(), tip_id).build()
            built.append((overflow_id, page, containers))
            n += 1
    errors.messages.extend(factory.share_selections([container for _, _, containers in built for container in containers]))
    order: list[str] = []
    count = sum(_emit(out, pages_dir, page_id, page, containers, order) for page_id, page, containers in built)
    return order, count


def _check_bookmarks(library: dict, order: list[str], marks: dict, context: page_context.Context, errors: specyaml.Errors) -> None:
    for item in library.get("catalog_bookmarks") or []:
        target = order[item["page"] % len(order)]
        bookmark = pbir.bookmark(item["name"], item["displayName"], target, [], [])
        bookmark[marks["options"]][marks["suppress_active_section"]] = False
        context.bookmarks.append(bookmark)
    known_bookmarks = {bookmark[marks["name"]] for bookmark in context.bookmarks}
    for identity, target in context.control_bookmarks:
        if target not in known_bookmarks:
            errors.messages.append(config.data(*datafiles.MESSAGES_CORE_REPORT)["writer"]["bookmark"].format(identity=identity, target=target))
    errors.check()


def _write_listings(
    out: storage.ItemFiles,
    root: PurePosixPath,
    pages_dir: PurePosixPath,
    vocab: dict,
    files: dict,
    marks: dict,
    order: list[str],
    context: page_context.Context,
) -> None:
    schema, listing = vocab["schema"]["key"], vocab["pages"]
    _json(out, pages_dir / files["pages"], {schema: pbir.schema_url("pages"), listing["page_order"]: order, listing["active_page_name"]: order[0]})
    bookmarks_dir = root / files["definition_folder"] / files["bookmarks_folder"]
    for bookmark in context.bookmarks:
        _json(out, storage.child_path(bookmarks_dir, bookmark[marks["name"]], files["bookmark_suffix"]), bookmark)
    if context.bookmarks:
        listed = vocab["bookmarks"]
        items = [{listed["name"]: b[marks["name"]]} for b in context.bookmarks]
        _json(out, bookmarks_dir / files["bookmarks"], {schema: pbir.schema_url("bookmarks"), listed["items"]: items})


def _result(shown: dict, destination: Path, order: list[str], count: int, context: page_context.Context, factory: VisualFactory) -> dict:
    return {
        shown["folder"]: destination,
        shown["pages"]: len(order),
        shown["visuals"]: count,
        shown["bookmarks"]: len(context.bookmarks),
        shown["warnings"]: list(dict.fromkeys(factory.notes)),
        shown["slot_visuals"]: context.slot_visuals,
        **({shown["navigation_check"]: context.navigation_check} if context.navigation_check else {}),
    }


def _tooltip_spec(page_spec: dict, wording: str, errors: specyaml.Errors) -> dict:
    texts, given = config.data(*datafiles.MESSAGES_CORE_REPORT)["writer"], _spec_keys()
    name, held = given["page_name"], given["tooltip"]
    tooltip = page_spec[held]
    if not isinstance(tooltip, dict):
        errors.add(page_spec, held, texts["tooltip"].format(name=page_spec[name]))
        return {name: wording.format(name=page_spec[name])}
    for key in spec_keys.unknown(tooltip, spec_keys.TOOLTIP_KEYS):
        errors.add(tooltip, key, texts["tooltip_key"].format(name=page_spec[name], key=key) + spec_keys.gone(key))
    return {name: wording.format(name=page_spec[name]), **{k: v for k, v in tooltip.items() if k in spec_keys.TOOLTIP_KEYS}}


def _page_id(index: int, name: str) -> str:
    ids = config.data(*datafiles.REPORT_WRITER)["page_ids"]
    words = re.sub(ids["name_pattern"], ids["separator"], name.lower()).strip(ids["separator"])
    return ids["page"].format(number=index + 1, name=words)[: pbir.PAGE_VISUAL_ID_MAX_LENGTH]


def _emit(out: storage.ItemFiles, pages_dir: PurePosixPath, page_id: str, page: dict, containers: list[dict], order: list[str]) -> int:
    vocab = pbir.names()
    files = vocab["files"]
    _json(out, pages_dir / page_id / files["page"], page)
    for c in containers:
        _json(out, pages_dir / page_id / files["visuals_folder"] / c[vocab["visual"]["name"]] / files["visual"], c)
    order.append(page_id)
    return len(containers)


def _write_static(
    out: storage.ItemFiles, theme: Theme, model: Model, data_source: str, model_id: str, report: dict, assets: dict, asset_types: dict | None = None
) -> None:
    vocab, texts = pbir.names(), config.data(*datafiles.MESSAGES_CORE_REPORT)["writer"]
    files, packages, keys = vocab["files"], vocab["resources"], vocab["report"]
    root = PurePosixPath()
    resources = root / files["static_resources"] / files["registered_resources"]
    theme_path = storage.child_path(resources, theme.name, files["theme_suffix"])
    theme_file = theme_path.name
    _json(out, theme_path, theme.power_bi_theme() | {vocab["theme"]["name"]: theme_file})
    image = config.data(*datafiles.REPORT_HEADERS)["item_kinds"]["image"]
    used = [name for name in (theme.brand["logo"], Layout(theme.layout).canvas["background"]["image"]) if name != regions.NONE]
    used.extend(slot.navigation["selected_asset"] for slot in Layout(theme.layout).slots if slot.navigation.get("selected_asset"))
    used.extend(item["asset"] for slot in Layout(theme.layout).slots for item in slot.header.get("items", []) if item.get("kind") == image)
    asset_types = asset_types or {}
    used.extend(asset_types)
    allowed = packages["asset_types"]
    items = [{keys["name"]: theme_file, keys["path"]: theme_file, keys["type"]: packages["theme_type"]}]
    for name in dict.fromkeys(used):
        if name not in assets:
            raise SpecError(texts["asset"].format(name=name))
        out.add(storage.child_path(resources, name), assets[name])
        resource_type = asset_types.get(name, allowed["image"])
        if resource_type not in allowed.values():
            raise SpecError(texts["resource_type"].format(name=name, resource_type=resource_type))
        items.append({keys["name"]: name, keys["path"]: name, keys["type"]: resource_type})
    schema, definition, written = vocab["schema"]["key"], vocab["definition"], vocab["definition_values"]
    connection = written["connection_string"].format(data_source=data_source, model=model.name, model_id=model_id)
    reference = {definition["by_connection"]: {definition["connection_string"]: connection}}
    item = {schema: pbir.schema_url("definition"), definition["version"]: written["version"], definition["dataset_reference"]: reference}
    _json(out, root / files["definition"], item)
    definition_dir = root / files["definition_folder"]
    _json(out, definition_dir / files["version"], {schema: pbir.schema_url("version"), vocab["version"]["version"]: vocab["version_values"]["version"]})
    values = vocab["report_values"]
    _json(
        out,
        definition_dir / files["report"],
        {
            schema: pbir.schema_url("report"),
            keys["layout_optimization"]: values["layout_optimization"],
            keys["theme_collection"]: {
                keys["custom_theme"]: {
                    keys["name"]: theme_file,
                    keys["report_version_at_import"]: values["report_version_at_import"],
                    keys["type"]: packages["package_type"],
                }
            },
            keys["resource_packages"]: [{keys["name"]: packages["package"], keys["type"]: packages["package_type"], keys["items"]: items}],
            keys["settings"]: {
                keys["use_stylable_visual_container_header"]: bool(report["use_stylable_visual_container_header"]),
                keys["default_drill_filter_other_visuals"]: bool(report["default_drill_filter_other_visuals"]),
                keys["allow_change_filter_types"]: bool(report["allow_change_filter_types"]),
            },
        },
    )


def _json(out: storage.ItemFiles, path, data: dict) -> None:
    out.add(path, textfiles.encode(json.dumps(data, indent=config.data(*datafiles.REPORT_WRITER)["json"]["indent"], ensure_ascii=False)))
