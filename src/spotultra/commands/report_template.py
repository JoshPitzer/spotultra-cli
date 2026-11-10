import json
from pathlib import Path

import yaml

from .. import config
from ..core import catalog, pbip, settings
from ..core.model import spec as model_spec
from ..core.model import tmdl
from ..core.report import slots, writer
from ..errors import ProjectError, ServiceError, SpecError
from ..service import fabric, powerbi
from . import example, state

TINT_SPREAD = 0.1
SHADE_STEPS = 64
ACTIONS = ("new", "set", "default", "check", "preview", "asset")
STAND_INS_FILE = "stand-ins.yaml"
PREVIEW_FILES = ("model.yaml", "report.yaml", STAND_INS_FILE)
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
):
    root = catalog.resolve(None, Path.cwd())
    if action is None:
        return catalog.report_templates(root)
    if action == "new":
        copied = catalog.locate_report_template(root, source)
        problems = settings.problems_in(copied)
        if problems:
            raise SpecError("\n".join([f"{catalog.template_record(copied)['name']} ({copied.name}) cannot be copied until it is valid:", *problems]))
        found = example.arrangement(root, staged) if staged else None
        made = catalog.new_report_template(root, name, copied, default)
        if found:
            made |= arrange(catalog.locate_report_template(root, made["report_template"]), found)
        made["next"] = (
            f"set its values with `spotultra report-template set {made['report_template']} --value <file>.<path>=<value>` "
            f"or `-f <values.yaml>`; `spotultra report-template default {made['report_template']}` makes it the default"
        )
        return made
    if action == "check":
        return check(root, reference)
    if action == "preview":
        return preview(root, reference, workspace, replace)
    if not (reference or "").strip():
        raise ProjectError(f"report-template {action} names the template: its id or name; `spotultra report-template` lists them")
    folder = catalog.locate_report_template(root, reference)
    if action == "default":
        return {**catalog.set_default_report_template(root, folder), "name": catalog.template_record(folder)["name"]}
    if action == "asset":
        return asset(folder, file, remove, replace)
    if staged:
        if values or file:
            raise ProjectError("report-template set takes `--example <id>` alone: it takes the page arrangement from the staged example again")
        return arrange(folder, example.arrangement(root, staged))
    return settings.set_values(folder, parse(values or [], file))


def arrange(folder: Path, found: dict) -> dict:
    values = {"layout": slots.arranged(found["size"], found["regions"])}
    if found["colour"]:
        values["theme"] = {"colors": {"canvas": found["colour"]}}
    if found["title_ink"]:
        values.setdefault("styles", {})["text_runs"] = {"page_title": {"color": found["title_ink"]}}
    if found["palette"]:
        base, held = catalog.shipped_report_template()["theme"], catalog.read_report_template(folder)["theme"]
        followed = {}
        for name, shipped in base["colors"].items():
            texts = [held["colors"][text] for text in ("ink", "panel") if text != name]
            if held["colors"].get(name) in (shipped, _readable(_mixed(shipped, base["data_colors"][0], held["data_colors"][0]), shipped, texts)):
                followed[name] = _readable(_mixed(shipped, base["data_colors"][0], found["palette"][0]), shipped, texts)
        values["theme"] = {"data_colors": found["palette"], "colors": {**followed, **values.get("theme", {}).get("colors", {})}}
    if found["background"]:
        values["layout"]["canvas"]["background"] = {"image": catalog.add_asset(folder, found["background"], True)["asset"]}
    current = catalog.read_report_template(folder)
    tiles = current["rules"]["slicers"]["modes"].get("tiles")
    if found["tiles"] and isinstance(tiles, dict) and "visual" in tiles:
        row = {"orientation": 2, "rowCount": 1, "columnCount": found["tiles"]["columns"], "cellPadding": found["tiles"]["gap"]}
        values["rules"] = {"slicers": {"modes": {"tiles": {"objects": {"layout": [{"properties": row}]}}}}}
    if found["slicer_fill"]:
        held, backing = current["styles"]["slicer"], {"solid": found["slicer_fill"]}
        values.setdefault("styles", {})["slicer"] = {
            "objects": {key: _with((held.get("objects") or {}).get(key), {"background": backing}) for key in ("header", "items")},
            "container": {"background": _with((held.get("container") or {}).get("background"), {"show": True, "color": backing, "transparency": 0})},
        }
    if found["navigation"]:
        look = _navigation_look(current["styles"]["navigation"].get("objects") or {}, found["navigation"])
        values.setdefault("styles", {})["navigation"] = {"objects": look}
    return {"example": found["example"], **settings.set_values(folder, values)}


def _navigation_look(held: dict, states: dict) -> dict:
    by_state = {"default": states["normal"], "hover": states["normal"], **({"selected": states["selected"]} if states["selected"] else {})}
    text = {name: {"fontColor": {"solid": state["ink"]}} for name, state in by_state.items() if state["ink"]}
    fill = {name: {"fillColor": {"solid": state["fill"]}, "transparency": 100 if state["plain"] else 0} for name, state in by_state.items()}
    lined = {name: {"lineColor": {"solid": state["outline"]}, "weight": 1} for name, state in by_state.items() if state["outline"]}
    return {
        "text": _stated(held.get("text"), text),
        "fill": _stated(held.get("fill"), fill),
        "outline": _with(_stated(held.get("outline"), lined), {"show": bool(lined)}),
    }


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


def _with(entries: list | None, properties: dict) -> list:
    held = [dict(entry) for entry in entries or []]
    plain = next((entry for entry in held if "selector" not in entry), None)
    if plain is None:
        return [*held, {"properties": properties}]
    plain["properties"] = {**plain.get("properties", {}), **properties}
    return held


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


def preview(root: Path, reference: str | None, workspace: str | None, replace: bool) -> dict:
    home = catalog.preview_dir(root)
    for name in PREVIEW_FILES:
        if not (home / name).is_file():
            raise ProjectError(f"{home / name} is missing: `spotultra catalog init` writes the template preview; nothing else does")
    folder = catalog.locate_report_template(root, reference)
    record = catalog.template_record(folder)
    template = settings.report_template_in(folder)
    shipped = catalog.shipped_report_template()
    model, warnings = model_spec.load(home / "model.yaml", rules=shipped["rules"])
    workspace_id = fabric.workspace_id(workspace or MY_WORKSPACE)
    known = _state(home)
    build = home / WORK_DIR / BUILD_DIR
    model_folder = tmdl.write(model, build)
    parts = pbip.parts(model_folder)
    digest = pbip.digest(parts)
    existing = fabric.find(workspace_id, "SemanticModel", model.name)
    same_place = known.get("workspace_id") == workspace_id
    deployed = {"name": model.name, "id": existing}
    if existing and same_place and known.get("model_id") == existing and known.get("model_sha256") == digest:
        deployed["unchanged"] = True
    else:
        _refuse_foreign(existing, known.get("model_id") if same_place else None, "SemanticModel", model.name, replace)
        item = fabric.deploy(workspace_id, "SemanticModel", model.name, parts, existing)
        deployed["id"] = item["id"]
        refresh = powerbi.refresh(workspace_id, item["id"])
        if refresh.get("status") != "Completed":
            raise ServiceError(f"the preview model did not refresh ({refresh.get('status')}): {refresh.get('error') or 'no detail'}")
        deployed["refreshed"] = True
        known = {**known, "workspace_id": workspace_id, "model_id": item["id"], "model_sha256": digest, "model_deployed_at": state.now()}
        _write_state(home, known)
    held = slots.read(template["layout"].get("slots"))
    spec = composed(_stand_ins(home / STAND_INS_FILE), held) if held else writer.load(home / "report.yaml")
    library = {**template, "rules": {**template["rules"], **{section: shipped["rules"][section] for section in MODEL_SECTIONS}}}
    data_source = f"{config.get('cloud', 'powerbi_xmla')}/{fabric.workspace_name(workspace_id)}"
    built = writer.write(spec, model, build, library, data_source, deployed["id"], outline=True)
    report_parts = pbip.parts(built["folder"])
    report_name = pbip.identify(built["folder"])[1]
    existing_report = fabric.find(workspace_id, "Report", report_name)
    _refuse_foreign(existing_report, known.get("report_id") if same_place else None, "Report", report_name, replace)
    report = fabric.deploy(workspace_id, "Report", report_name, report_parts, existing_report)
    known = {**known, "report_id": report["id"], "report_template": folder.name, "report_deployed_at": state.now()}
    _write_state(home, known)
    return {
        "report_template": folder.name,
        "name": record["name"],
        "workspace_id": workspace_id,
        "model": deployed,
        "report": {"name": report_name, "id": report["id"], "pages": built["pages"], "visuals": built["visuals"]},
        "warnings": [*warnings, *built["warnings"]],
        "url": powerbi.report_url(workspace_id, report["id"]),
        "next": (
            f"open the URL with the user and look at the template together; change it with `spotultra report-template set {folder.name} ...`, "
            "then run `spotultra report-template preview` again with the same template to show the change"
        ),
    }


def composed(pool: dict, held: list[slots.Slot]) -> dict:
    pages = []
    for index, page in enumerate(pool["pages"]):
        content = {}
        for role, key in slots.PAGE_KEYS.items():
            items, count = pool[key], len(slots.of(held, role))
            start = 0 if key == "slicers" else index * count
            if count:
                content[key] = [items[(start + offset) % len(items)] for offset in range(min(count, len(items)))]
        pages.append({**page, **content})
    return {"name": pool["name"], "pages": pages}


def _stand_ins(path: Path) -> dict:
    try:
        pool = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise ProjectError(f"{path}: not readable as YAML: {e}") from None
    lists = ("pages", *slots.PAGE_KEYS.values())
    if not isinstance(pool, dict) or not pool.get("name") or any(not isinstance(pool.get(key), list) or not pool[key] for key in lists):
        raise ProjectError(f"{path}: expected `name` and a list for each of {', '.join(lists)}")
    return pool


def _refuse_foreign(existing: str | None, known_id: str | None, item_type: str, name: str, replace: bool) -> None:
    if existing and existing != known_id and not replace:
        raise ProjectError(
            f"{item_type} '{name}' already exists in the workspace (id {existing}) and was not deployed by the template preview; pass --replace to overwrite it"
        )


def _state(home: Path) -> dict:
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
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1) + "\n")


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
