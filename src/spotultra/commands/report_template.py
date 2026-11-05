import json
from pathlib import Path

import yaml

from .. import config
from ..core import catalog, pbip, settings
from ..core.model import spec as model_spec
from ..core.model import tmdl
from ..core.report import writer
from ..errors import ProjectError, ServiceError, SpecError
from ..service import fabric, powerbi
from . import state

ACTIONS = ("new", "set", "default", "check", "preview", "asset", "example")
PREVIEW_FILES = ("model.yaml", "report.yaml")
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
):
    root = catalog.resolve(None, Path.cwd())
    if action is None:
        return catalog.report_templates(root)
    if action == "new":
        copied = catalog.locate_report_template(root, source)
        problems = settings.problems_in(copied)
        if problems:
            raise SpecError("\n".join([f"{catalog.template_record(copied)['name']} ({copied.name}) cannot be copied until it is valid:", *problems]))
        made = catalog.new_report_template(root, name, copied, default)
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
    if action == "example":
        if not file:
            return {**catalog.template_record(folder), "examples": catalog.examples(folder)}
        added = catalog.add_example(folder, file)
        added["next"] = f"the image is kept under {catalog.EXAMPLES_DIR}/ of the template with the time it was shared; nothing reads it yet"
        return added
    return settings.set_values(folder, parse(values or [], file))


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
    spec = writer.load(home / "report.yaml")
    library = {**template, "rules": {**template["rules"], **{section: shipped["rules"][section] for section in MODEL_SECTIONS}}}
    data_source = f"{config.get('cloud', 'powerbi_xmla')}/{fabric.workspace_name(workspace_id)}"
    built = writer.write(spec, model, build, library, data_source, deployed["id"])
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
