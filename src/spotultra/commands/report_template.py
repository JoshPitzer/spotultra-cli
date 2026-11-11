import io
import json
from copy import deepcopy
from functools import partial
from pathlib import Path

import yaml
from PIL import Image

from .. import config
from ..core import catalog, pbip, settings, storage, visual_vocabulary
from ..core.model import tmdl
from ..core.report import regions, slots, writer
from ..core.report.fields import Fields
from ..core.report.layout import Box
from ..core.report.theme import Theme
from ..core.report.visuals import VisualFactory
from ..errors import ProjectError, ServiceError, SpecError
from ..service import fabric, powerbi
from . import example, preview_content, report_members, state, visual_catalog

TINT_SPREAD = 0.1
SHADE_STEPS = 64
ACTIONS = ("new", "set", "default", "check", "preview", "asset", "logo")
STAND_INS_FILE = "stand-ins.yaml"
MODEL_SECTIONS = ("card_zero", "prior_year", "formats", "model", "draft")
WORK_DIR = ".spotultra"
STATE_FILE = "state.json"
BUILD_DIR = "build"
MY_WORKSPACE = "My Workspace"


def run(
    action: str | None,
    reference: str | None,
    name: str | None = None,
    source: str | None = None,
    default: bool = False,
    values: list[str] | None = None,
    file: str | None = None,
    workspace: str | None = None,
    replace: bool = False,
    remove: str | None = None,
    staged: str | None = None,
    logo_name: str | None = None,
):
    root = catalog.resolve(None, Path.cwd())
    if logo_name and not (staged and action in ("new", "set")):
        raise ProjectError("--logo gives one of the catalog's logos to a template made from an example: use it on `new` or `set` with `--example <id>`")
    if action == "preview":
        return preview(root, reference, workspace, replace)
    if action == "set" and staged and (values or file):
        raise ProjectError("report-template set takes `--example <id>` alone: it takes the page arrangement from the staged example again")
    found = example.arrangement(root, staged) if staged and action in ("new", "set") else None
    with catalog.template_lock(root):
        if action is None:
            return catalog.report_templates(root)
        if action == "check":
            return check(root, reference)
        if action == "logo":
            return logo(root, reference, file, default, replace)
        if action == "new":
            copied = catalog.locate_report_template(root, source)
            current = catalog.read_report_template(copied)
            problems = settings.problems_in(copied, current)
            if problems:
                raise SpecError("\n".join([f"{catalog.template_record(copied)['name']} ({copied.name}) cannot be copied until it is valid:", *problems]))
            prepare = partial(_arrange, folder=copied, current=current, found=found, logo=_logo_png(root, logo_name)) if found else None
            made = catalog.new_report_template(root, name, copied, default, prepare)
            made["next"] = example.next_step("template_from_image" if found else "template_copy", template=made["report_template"])
            return made
        if not (reference or "").strip():
            raise ProjectError(f"report-template {action} names the template: its id or name; `spotultra report-template` lists them")
        folder = catalog.locate_report_template(root, reference)
        if action == "default":
            return {**catalog.set_default_report_template(root, folder), "name": catalog.template_record(folder)["name"]}
        if action == "asset":
            return asset(folder, file, remove, replace)
        if found:
            chosen = _logo_png(root, logo_name) if logo_name else None
            return {**arrange(folder, found, chosen), "next": example.next_step("template_from_image", template=folder.name)}
        return settings.set_values(folder, parse(values or [], file))


def arrange(folder: Path, found: dict, logo: bytes | None = None) -> dict:
    return catalog.update_report_template(folder, partial(_arrange, folder=folder, current=catalog.read_report_template(folder), found=found, logo=logo))


def _logo_png(root: Path, name: str | None) -> bytes:
    path = catalog.logo(root, name)
    if path.suffix.lower() == ".png":
        return path.read_bytes()
    if path.suffix.lower() == ".svg":
        raise ProjectError(f"{path.name}: a logo slot made from an example takes a png, jpg or gif logo")
    out = io.BytesIO()
    with Image.open(path) as image:
        image.convert("RGBA").save(out, format="PNG")
    return out.getvalue()


def _arrange(destination: Path, *, folder: Path, current: dict, found: dict, logo: bytes | None = None) -> dict:
    values = {"layout": slots.arranged(found["size"], found["regions"])}
    bound = visual_vocabulary.read(catalog.root_of(folder), template=current)
    overrides = _slicer_overrides(found, bound.modes)
    navigation = {tuple(item["box"]): item["style"] for item in (found.get("navigation") or {}).get("items", [])}
    figures = {tuple(item["box"]): item["style"] for item in found.get("figures", [])}
    controls = {tuple(item["box"]): {"items": item["items"]} for item in found.get("controls", [])}
    visuals = _visual_overrides(found, bound.registry)
    selected = {style["visual"] for style in visuals.values()}
    additions = {name: bound.registry[name] for name in selected if name not in current["visuals"]}
    if additions:
        values["visuals"] = additions
    mode_additions = {
        style["mode"]: bound.modes[style["mode"]]
        for style in overrides.values()
        if style.get("mode") and style["mode"] not in current["rules"]["slicers"]["modes"]
    }
    if mode_additions:
        values["rules"] = {"slicers": {"modes": mode_additions}}
    headers = {tuple(item["box"]): {key: item[key] for key in ("surface", "items")} for item in found.get("headers", [])}
    for slot in values["layout"]["slots"]:
        box = (slot["x"], slot["y"], slot["x"] + slot["width"], slot["y"] + slot["height"])
        if slot["role"] == "navigation" and box in navigation:
            slot["navigation"] = navigation[box]
        if slot["role"] == "slicer" and box in overrides:
            slot["slicer"] = overrides[box]
        if slot["role"] == "figure" and box in figures:
            slot["figure"] = figures[box]
        if slot["role"] == "control" and box in controls:
            slot["control"] = controls[box]
        if slot["role"] == "visual" and box in visuals:
            slot["visual"] = visuals[box]
        if slot["role"] == "header":
            if box not in headers:
                raise ProjectError("a captured header element has no reviewed component definition; refine the header design before template creation")
            slot["header"] = headers[box]
    if found["colour"]:
        values["theme"] = {"colors": {"canvas": found["colour"]}}
    if found["text_runs"]:
        values.setdefault("styles", {})["text_runs"] = found["text_runs"]
    if found["palette"]:
        base, held = settings.palette_baseline(catalog.root_of(folder)), current["theme"]
        followed = {}
        for name, original in base["colors"].items():
            texts = [held["colors"][text] for text in ("ink", "panel") if text != name]
            if held["colors"].get(name) in (original, _readable(_mixed(original, base["primary"], held["data_colors"][0]), original, texts)):
                followed[name] = _readable(_mixed(original, base["primary"], found["palette"][0]), original, texts)
        values["theme"] = {"data_colors": found["palette"], "colors": {**followed, **values.get("theme", {}).get("colors", {})}}
    if found["background"] or found["colour"]:
        values["layout"]["canvas"]["background"] = {"image": found["background"] or regions.NONE}
    if found["navigation"] and not navigation:
        look = _navigation_look(current["styles"]["navigation"].get("objects") or {}, found["navigation"])
        held = [slot for slot in values["layout"]["slots"] if slot["role"] == "navigation"]
        if len(held) == 1:
            look["layout"] = [{"properties": _navigation_grid(held[0], found.get("navigation_samples") or [])}]
        values.setdefault("styles", {})["navigation"] = {"objects": look}
    captured = dict(found.get("assets", {}))
    for name in found.get("logo_assets", []):
        if logo is not None:
            captured[name] = logo
        elif name in current["assets"]:
            captured[name] = current["assets"][name]
    template = {**current, "assets": {**current["assets"], **captured}}
    changes = settings.write_values(folder, values, template, destination)
    for name, data in captured.items():
        target = storage.child_path(destination / catalog.ASSETS_DIR, name)
        if target.suffix.lower() not in catalog.IMAGE_SUFFIXES or target.is_symlink():
            raise ProjectError(f"invalid reviewed image asset name: {name!r}")
        target.write_bytes(data)
    return {"example": found["example"], **({"example_source": found["example_source"]} if "example_source" in found else {}), **changes}


def _slicer_overrides(found: dict, modes: dict) -> dict:
    out = {}
    for chosen in found.get("slicers", []):
        style = chosen["style"]
        mode = style.get("mode")
        if mode is not None and mode not in modes:
            raise ProjectError(
                f"example slicer mode {mode!r} is not supported by the selected template; choose one of {', '.join(modes)} with `example layers --design`"
            )
        out[tuple(chosen["box"])] = style
    return out


def _visual_overrides(found: dict, registry: dict) -> dict:
    out = {}
    for chosen in found.get("visuals", []):
        style = chosen["style"]
        if style.get("visual") not in registry or registry[style["visual"]]["style"] != style["kind"]:
            raise ProjectError(
                "the staged visual identity is not supported by this template; refine the chart-area design using the selected catalog vocabulary"
            )
        out[tuple(chosen["box"])] = style
    return out


def _navigation_look(held: dict, states: dict) -> dict:
    by_state = {
        **({"default": states["normal"], "hover": states["normal"]} if states["normal"] else {}),
        **({"selected": states["selected"]} if states["selected"] else {}),
    }
    text = {name: {"fontColor": {"solid": state["ink"]}} for name, state in by_state.items() if state["ink"]}
    fill = {name: {"fillColor": {"solid": state["fill"]}, "transparency": 100 if state["plain"] else 0} for name, state in by_state.items()}
    lined = {
        name: {"show": bool(state["outline"]), **({"lineColor": {"solid": state["outline"]}, "weight": 1} if state["outline"] else {})}
        for name, state in by_state.items()
    }
    return {
        **held,
        "text": _stated(held.get("text"), text),
        "fill": _stated(held.get("fill"), fill),
        "outline": _stated(held.get("outline"), lined),
    }


def _navigation_grid(slot: dict, samples: list[list[int]]) -> dict:
    axis = 1 if slot["height"] > slot["width"] else 0
    grid = {"orientation": int(config.get("navigator", "vertical" if axis else "horizontal"))}
    extent = min((box[axis + 2] - box[axis] for box in samples), default=0)
    if extent <= 0:
        return grid
    first, second = sorted(samples, key=lambda box: box[axis])[:2] if len(samples) > 1 else (samples[0], samples[0])
    between = second[axis] - first[axis + 2]
    gap = between if 0 < between < extent else 0
    cells = max(1, (slot["height" if axis else "width"] + gap) // (extent + gap))
    return {**grid, "rowCount" if axis else "columnCount": cells, "cellPadding": gap}


def _stated(entries: list | None, by_state: dict) -> list:
    held = [dict(entry) for entry in entries or []]
    for name, properties in by_state.items():
        own = next((entry for entry in held if entry.get("selector") == {"id": name}), None)
        if own is None:
            held.append({"properties": properties, "selector": {"id": name}})
        else:
            own["properties"] = {**own.get("properties", {}), **properties}
    return held


def _mixed(colour: str, old: str, new: str) -> str:
    seen, before, after = (tuple(bytes.fromhex(value[1:])) for value in (colour, old, new))
    if seen == before:
        return new.upper()
    for end in (255, 0):
        shares = [(c - b) / (end - b) for c, b in zip(seen, before, strict=True) if b != end]
        if shares and min(shares) > 0 and max(shares) < 1 and max(shares) - min(shares) <= TINT_SPREAD:
            share = sum(shares) / len(shares)
            return "#" + "".join(f"{round(a + share * (end - a)):02X}" for a in after)
    return colour


def _readable(colour: str, shipped: str, texts: list[str]) -> str:
    text = max(texts, key=lambda held: contrast(shipped, held))
    wanted = contrast(shipped, text)
    seen, end = tuple(bytes.fromhex(colour[1:])), 255 if _luminance(text) < _luminance(shipped) else 0
    for step in range(SHADE_STEPS + 1):
        shifted = "#" + "".join(f"{round(c + (end - c) * step / SHADE_STEPS):02X}" for c in seen)
        if contrast(shifted, text) >= wanted:
            return shifted
    return shifted


def contrast(first: str, second: str) -> float:
    lighter, darker = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _luminance(colour: str) -> float:
    linear = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in bytes.fromhex(colour[1:])]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def logo(root: Path, name: str | None, file: str | None, default: bool, replace: bool) -> dict | list[dict]:
    name = (name or "").strip() or None
    if file:
        added = catalog.add_logo(root, file, name, replace)
        if default:
            added.update(catalog.set_default_logo(root, added["logo"]))
            added["logos"] = catalog.logos(root)
        else:
            added["next"] = (
                f"`spotultra report-template logo {added['logo']} --default` makes it the logo a new template takes; "
                f"`--logo {added['logo']}` on `report-template new` or `set` with `--example` gives it to one template"
            )
        return added
    if default:
        if not name:
            raise ProjectError("report-template logo --default names the logo; `spotultra report-template logo` lists the catalog's logos")
        return catalog.set_default_logo(root, name)
    if name:
        raise ProjectError("report-template logo <name> takes `--file <image>` to add that logo or `--default` to make it the default")
    return catalog.logos(root)


def asset(folder: Path, file: str | None, remove: str | None, replace: bool) -> dict:
    if file and remove:
        raise ProjectError("report-template asset adds `--file <image>` or removes `--remove <name>`, not both")
    if file:
        added = catalog.add_asset(folder, file, replace)
        added["next"] = (
            f"name it: `spotultra report-template set {folder.name} --value theme.brand.logo={added['asset']}` for the logo the header or footer shows, "
            f"or `--value layout.canvas.background.image={added['asset']}` for the page background"
        )
        return added
    if remove:
        template = catalog.read_report_template(folder)
        used = [
            where
            for where, name in (
                ("theme.brand.logo", template["theme"].get("brand", {}).get("logo")),
                ("layout.canvas.background.image", template["layout"].get("canvas", {}).get("background", {}).get("image")),
            )
            if name == remove
        ]
        used += [
            f"layout.slots[{index}].header.{child['id']}.asset"
            for index, slot in enumerate(template["layout"].get("slots") or [])
            for child in slot.get("header", {}).get("items", [])
            if child.get("kind") == "image" and child.get("asset") == remove
        ]
        used += [
            f"layout.slots[{index}].navigation.selected_asset"
            for index, slot in enumerate(template["layout"].get("slots") or [])
            if slot.get("navigation", {}).get("selected_asset") == remove
        ]
        return catalog.remove_asset(folder, remove, used)
    return {**catalog.template_record(folder), "assets": sorted(catalog.read_assets(folder))}


def check(root: Path, reference: str | None) -> list[dict]:
    templates = catalog.report_templates_index(root).parent
    homes = [catalog.locate_report_template(root, reference)] if reference else [templates / t["report_template"] for t in catalog.report_templates(root)]
    results = []
    for home in homes:
        try:
            problems = settings.problems_in(home)
        except ProjectError as e:
            problems = [str(e)]
        results.append({**catalog.template_record(home), "problems": problems})
    failed = [r for r in results if r["problems"]]
    if failed:
        raise SpecError("\n".join(f"{r['name']} ({r['report_template']}): {p}" for r in failed for p in r["problems"]))
    return [{**r, "ok": True} for r in results]


def preview(root: Path, reference: str | None, workspace: str | None, replace: bool, gallery: bool = False, component: str | None = None) -> dict:
    home = catalog.preview_dir(root.resolve())
    build = home / WORK_DIR / BUILD_DIR
    if build.resolve() != build:
        raise ProjectError(f"{build}: the preview build directory must stay inside the catalog without symbolic links")
    with catalog.template_lock(root):
        folder = catalog.locate_report_template(root, reference)
        record = catalog.template_record(folder)
        template = settings.report_template_in(folder)
        record["template_sha256"] = settings.template_digest(template)
    held = slots.read(template["layout"].get("slots"))
    for name in ("model.yaml", STAND_INS_FILE if held and not gallery else "report.yaml"):
        if not (home / name).is_file():
            raise ProjectError(f"{home / name} is missing: `spotultra catalog init` writes the template preview; nothing else does")
    model, bound = visual_catalog.load(root, template["visuals"], template["rules"]["slicers"]["modes"])
    library = _preview_library(template, bound)
    if gallery:
        library["layout"].pop("slots", None)
        spec = _catalog_report(model, bound, library, component)
    elif held:
        spec = composed(_stand_ins(home / STAND_INS_FILE), held, bound, library["rules"], library["visuals"])
        visual_slots = [slot for slot in library["layout"]["slots"] if slot["role"] == "visual"]
        for slot, definition in zip(visual_slots, spec["pages"][0]["visuals"], strict=True):
            slot["visual"] = preview_content.normalized_style(bound, slot.get("visual") or {}, definition, library["visuals"])
        slicer_slots = [slot for slot in library["layout"]["slots"] if slot["role"] == "slicer"]
        for slot, definition in zip(slicer_slots, spec["pages"][0]["slicers"], strict=True):
            style = _slicer_style(slot.get("slicer") or {}, library["rules"])
            slot["slicer"] = preview_content.normalized_slicer(bound, style, definition, bound.modes)
    else:
        spec = preview_content.report(writer.load(home / "report.yaml"), bound)
    with storage.lock(home / WORK_DIR / "deploy.lock"):
        return _deploy_preview(home, record, spec, model, library, workspace, replace)


def _deploy_preview(home: Path, record: dict, spec: dict, model, library: dict, workspace: str | None, replace: bool) -> dict:
    known = _state(home)
    workspace_id = fabric.workspace_id(workspace or known.get("workspace_id") or MY_WORKSPACE)
    if known.get("workspace_id") != workspace_id:
        known = {"workspace_id": workspace_id}
    build = home / WORK_DIR / BUILD_DIR
    model_folder = tmdl.write(model, build)
    parts = pbip.parts(model_folder)
    digest = pbip.digest(parts)
    existing = fabric.find(workspace_id, "SemanticModel", model.name)
    _refuse_foreign(existing, known.get("model_id"), "SemanticModel", model.name, replace)
    owned = existing is not None and existing == known.get("model_id")
    deployed = {"name": model.name, "id": existing}
    if owned and known.get("model_sha256") == digest:
        deployed["unchanged"] = True
    else:
        if not owned or known.get("model_pending_sha256") != digest:
            known.pop("model_sha256", None)
            known.pop("model_pending_sha256", None)
            if owned:
                _write_state(home, known)
            item = fabric.deploy(workspace_id, "SemanticModel", model.name, parts, existing)
            deployed["id"] = item["id"]
            known.update(model_id=item["id"], model_pending_sha256=digest, model_deployed_at=state.now())
            _write_state(home, known)
        refresh = powerbi.refresh(workspace_id, deployed["id"])
        if refresh.get("status") != "Completed":
            raise ServiceError(f"the preview model did not refresh ({refresh.get('status')}): {refresh.get('error') or 'no detail'}")
        deployed["refreshed"] = True
        known["model_sha256"] = known.pop("model_pending_sha256")
        _write_state(home, known)
    data_source = f"{config.get('cloud', 'powerbi_xmla')}/{fabric.workspace_name(workspace_id)}"
    members = report_members.resolve(spec, model, library, lambda query: powerbi.execute_dax(workspace_id, deployed["id"], query))
    built = writer.write(spec, model, build, library, data_source, deployed["id"], outline=True, palette_members=members)
    report_parts = pbip.bind_for_service(pbip.parts(built["folder"]), deployed["id"])
    report_name = pbip.identify(built["folder"])[1]
    existing_report = fabric.find(workspace_id, "Report", report_name)
    _refuse_foreign(existing_report, known.get("report_id"), "Report", report_name, replace)
    report = fabric.deploy(workspace_id, "Report", report_name, report_parts, existing_report)
    known.update(
        report_id=report["id"],
        report_template=record["report_template"],
        report_deployed_at=state.now(),
        report_build={
            "folder": built["folder"].name,
            "sha256": pbip.digest(report_parts),
            "template_sha256": record["template_sha256"],
            "slot_visuals": built["slot_visuals"],
        },
    )
    _write_state(home, known)
    return {
        "report_template": record["report_template"],
        "name": record["name"],
        "tenant_id": config.get("tenant", "id"),
        "workspace_id": workspace_id,
        "model": deployed,
        "report": {"name": report_name, "id": report["id"], "pages": built["pages"], "visuals": built["visuals"]},
        "warnings": built["warnings"],
        "url": powerbi.report_url(workspace_id, report["id"]),
        "next": example.next_step(
            "preview_from_image" if library["layout"].get("slots") else "preview_from_template",
            template=record["report_template"],
            source="" if record.get("example_source") else " --example <reviewed-example-id>",
        ),
    }


def _preview_library(template: dict, bound: preview_content.Catalog) -> dict:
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


def _slicer_style(style: dict, rules: dict) -> dict:
    if style.get("mode"):
        return style
    configured = rules["slicers"]
    return {**style, "mode": configured["date"] if style.get("field_type") == "date" else configured["default"]}


def composed(pool: dict, held: list[slots.Slot], bound: preview_content.Catalog, rules: dict | None = None, registry: dict | None = None) -> dict:
    if not isinstance(bound, preview_content.Catalog):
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
                content[key] = [preview_content.visual(bound, slot, index * len(places) + offset) for offset, slot in enumerate(places)]
            elif role == "figure":
                content[key] = [preview_content.figure(bound, slot, index * len(places) + offset) for offset, slot in enumerate(places)]
            else:
                modes = bound.modes
                content[key] = [
                    preview_content.slicer(bound, slots.Slot(slot.role, slot.box, slicer=_slicer_style(slot.slicer, rules)), modes, offset)
                    for offset, slot in enumerate(places)
                ]
        pages.append({**page, **content})
    return {"name": pool["name"], "pages": pages}


def _catalog_report(model, bound: preview_content.Catalog, library: dict, component: str | None = None) -> dict:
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
            visual = preview_content.visual(bound, slot)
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


def catalog_preview(component: str | None = None, workspace: str | None = None) -> dict:
    root = catalog.resolve(None, Path.cwd())
    return preview(root, None, workspace, False, gallery=True, component=component)


def _stand_ins(path: Path) -> dict:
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


def _refuse_foreign(existing: str | None, known_id: str | None, item_type: str, name: str, replace: bool) -> None:
    if existing and existing != known_id and not replace:
        raise ProjectError(
            f"{item_type} '{name}' already exists in the workspace (id {existing}) and was not deployed by the template preview; pass --replace to overwrite it"
        )


def _state(home: Path) -> dict:
    records = _state_document(home).get("tenants", {})
    if not isinstance(records, dict):
        raise ProjectError("preview state tenants must be a mapping")
    selected = records.get(config.get("tenant", "id"), {})
    if not isinstance(selected, dict):
        raise ProjectError("preview state for the selected tenant must be a mapping")
    return selected


def _state_document(home: Path) -> dict:
    path = home / WORK_DIR / STATE_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path}: unreadable preview state: {e}") from None
    return data if isinstance(data, dict) else {}


def _write_state(home: Path, data: dict) -> None:
    path = home / WORK_DIR / STATE_FILE
    with storage.lock(path.with_suffix(".lock")):
        records = _state_document(home).get("tenants", {})
        if not isinstance(records, dict):
            raise ProjectError("preview state tenants must be a mapping")
        records = {**records, config.get("tenant", "id"): dict(data)}
        storage.atomic_json(path, {"tenants": records})


def parse(values: list[str], file: str | None) -> dict:
    if bool(values) == bool(file):
        raise ProjectError("report-template set takes `--value <file>.<path>=<value>` (repeatable) or `-f <values.yaml>`, not both and not neither")
    if file:
        path = Path(file)
        if not path.is_file():
            raise ProjectError(f"{path} not found")
        try:
            data = yaml.safe_load(path.read_text())
        except (OSError, ValueError, yaml.YAMLError) as e:
            raise ProjectError(f"{path}: not readable as YAML: {e}") from None
        if not isinstance(data, dict) or not data:
            raise ProjectError(f"{path}: expected a mapping of template files to the values to set, such as theme: {{colors: {{accent: '#1B8CF5'}}}}")
        return data
    out: dict = {}
    for item in values:
        key, sep, raw = item.partition("=")
        parts = [p for p in key.strip().split(".")]
        if not sep or len(parts) < 2 or any(not p for p in parts):
            raise ProjectError(f"{item!r}: a value is written <file>.<path>=<value>, such as theme.colors.accent=#1B8CF5")
        node = out
        for depth, part in enumerate(parts[:-1]):
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ProjectError(f"{item!r}: {'.'.join(parts[: depth + 1])} is already set to a value by an earlier --value")
        if parts[-1] in node:
            raise ProjectError(f"{item!r}: {key.strip()} is already set by an earlier --value; give each path once")
        node[parts[-1]] = scalar(raw.strip())
    return out


def scalar(raw: str):
    if raw == "":
        return ""
    try:
        value = yaml.safe_load(raw)
    except yaml.YAMLError:
        return raw
    if value is None and raw not in ("null", "~"):
        return raw
    if isinstance(value, dict) and ":" not in raw:
        return raw
    return value
