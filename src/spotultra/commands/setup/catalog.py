import sys
from pathlib import Path

import yaml

from ... import config, datafiles
from ...core import connection as core_connection
from ...core import datasource, library, project, raw, requirement
from ...core.catalog import install as catalog_install
from ...core.catalog import inventory as catalog_inventory
from ...core.catalog import layout as catalog_layout
from ...core.catalog import mapping as catalog_mapping
from ...core.catalog import naming as catalog_naming
from ...core.catalog import roots as catalog_roots
from ...exchange import instructions, layout
from ..shared.session import project_records
from ..sources.connection import summaries


def evidence(home: Path) -> Path:
    return project.evidence_folder(project_records.recorded_directory(home) or home)


def init(force: bool = False) -> dict:
    result = catalog_install.create(force)
    result[layout.names()["result"]["next"]] = config.data(*datafiles.MESSAGES_SETUP)["catalog"]["next_init"].format(catalog=result["catalog"])
    return result


def status() -> dict:
    return catalog_roots.status(catalog_roots.catalog_root())


def run(action: str | None, force: bool, as_json: bool = False):
    actions = layout.names()["actions"]
    if action == actions["init"]:
        return init(force)
    if action == actions["status"]:
        return status()
    return report(as_json)


def steps() -> str:
    return (config.data_root().joinpath(*datafiles.CATALOG_STEPS)).read_text()


def next_texts() -> dict:
    return yaml.safe_load((config.data_root().joinpath(*datafiles.CATALOG_NEXT)).read_text()) or {}


def state() -> dict:
    found = {}
    catalog_roots.catalog_folder()
    root = catalog_roots.catalog_root(required=False)
    names = layout.names()
    report_keys = names["catalog_report"]
    if root is None:
        found[report_keys["catalog"]] = None
    else:
        tenant = catalog_roots.tenant(required=False)
        found[report_keys["catalog"]] = str(root)
        found[report_keys["requirements"]] = [_requirement_state(root, r, tenant) for r in requirement.listing(root)]
        found[report_keys["data_sources"]] = datasource.listing(root, tenant)
        mapping = catalog_mapping.mapping(root)
        usable = {cid for ds in mapping for cid in catalog_mapping.usable_connections(root, ds, tenant, mapping)}
        shown = [report_keys[key] for key in ("connection", "name", "type", "path", "profile", "data_source")]
        found[report_keys["connections"]] = [{k: c.get(k) for k in shown} for c in summaries.listing(root) if c[report_keys["connection"]] in usable]
        found[report_keys["projects"]] = {
            name: _count(root / catalog_layout.PROJECTS_DIR / name) for name in (catalog_layout.SEMANTIC_MODELS_DIR, catalog_layout.INTERACTIVE_REPORTS_DIR)
        }
        registered = {p[report_keys["project"]] for r in found[report_keys["requirements"]] for kind in r[report_keys["projects"]].values() for p in kind}
        orphans = [str(p) for p in _project_folders(root) if p.name not in registered]
        if orphans:
            found[report_keys["unregistered_projects"]] = orphans
        found[report_keys["deployed"]] = catalog_inventory.inventory(root)[names["inventory"]["deployed"]]
        found[report_keys["naming"]] = {report_keys["naming_file"]: str(catalog_naming.naming_path(root)), **catalog_naming.naming(root)}
    return found


def _requirement_state(root: Path, listed: dict, tenant: str | None) -> dict:
    names = layout.names()
    report_keys, listing = names["catalog_report"], names["requirement_listing"]
    home = root / catalog_layout.REQUIREMENTS_DIR / listed[listing["requirement"]]
    mapping = catalog_mapping.mapping(root)
    sources = []
    for ds in requirement.named_sources(home):
        ds_home = root / catalog_layout.DATA_SOURCES_DIR / ds
        record = datasource.record(ds_home) if (ds_home / datasource.RECORD_FILE).is_file() else {}
        documents = len(raw.manifest(ds_home)[names["raw_manifest"]["documents"]]) if (ds_home / raw.RAW_DIR / raw.MANIFEST_FILE).is_file() else 0
        connections = [
            {
                report_keys["connection"]: cid,
                report_keys["profile"]: summaries.profiled(root, cid),
                **summaries.profile_state(root, cid),
                **summaries.profile_choice(root, cid),
            }
            for cid in catalog_mapping.usable_connections(root, ds, tenant, mapping)
        ]
        sources.append(
            {
                report_keys["data_source"]: ds,
                report_keys["name"]: record.get(names["data_source_record"]["name"]) or ds,
                report_keys["connections"]: connections,
                report_keys["no_connection"]: catalog_mapping.no_connection(root, ds, mapping),
                report_keys["documents"]: documents,
            }
        )
    projects = {
        kind: [
            {
                report_keys["project"]: pid,
                report_keys["folder"]: str(
                    project_records.recorded_directory(project_records.project_home(root, kind, pid)) or project_records.project_home(root, kind, pid)
                ),
                report_keys["built"]: evidence(project_records.project_home(root, kind, pid)).is_dir(),
                report_keys["evidence"]: str(evidence(project_records.project_home(root, kind, pid))),
            }
            for pid in ids
        ]
        for kind, ids in requirement.projects_of(home).items()
    }
    return {**{k: v for k, v in listed.items() if k != listing["projects"]}, report_keys["data_sources"]: sources, report_keys["projects"]: projects}


def plan(found: dict) -> tuple[str, dict]:
    names = layout.names()
    report_keys, listing = names["catalog_report"], names["requirement_listing"]
    if not found.get(report_keys["catalog"]):
        return "no_catalog", {}
    if not found.get(report_keys["requirements"]):
        return "no_requirement", {}
    for r in found[report_keys["requirements"]]:
        context = {"requirement": r[listing["requirement"]], "title": r.get(listing["name"]) or r[listing["requirement"]]}
        chosen = _source_step(r, report_keys, listing, context) or _project_step(found, r, report_keys, listing, context)
        if chosen:
            return chosen
    return "built", {}


def _source_step(r, report_keys, listing, context) -> tuple[str, dict] | None:
    if not r.get(listing["documents"]):
        return "no_raw", context
    if not r[report_keys["data_sources"]]:
        return "no_data_source", context
    needing = [d for d in r[report_keys["data_sources"]] if not d[report_keys["no_connection"]]]
    unconnected = [d[report_keys["name"]] for d in needing if not d[report_keys["connections"]]]
    if unconnected:
        return "no_connection", {**context, "data_source": ", ".join(unconnected)}
    unprofiled = [d for d in needing if not any(c[report_keys["profile"]] for c in d[report_keys["connections"]])]
    if unprofiled:
        return "no_profile", {
            **context,
            "data_source": unprofiled[0][report_keys["name"]],
            "connections": ", ".join(c[report_keys["connection"]] for c in unprofiled[0][report_keys["connections"]]),
        }
    undocumented = [d[report_keys["name"]] for d in r[report_keys["data_sources"]] if not d[report_keys["documents"]]]
    if undocumented:
        return "no_source_documentation", {**context, "undocumented": ", ".join(undocumented)}


def _project_step(found, r, report_keys, listing, context) -> tuple[str, dict] | None:
    projects = r[report_keys["projects"]]
    models, reports = projects[catalog_layout.SEMANTIC_MODELS_DIR], projects[catalog_layout.INTERACTIVE_REPORTS_DIR]
    if not models:
        return "no_project", {
            **context,
            "next_project": {
                report_keys["requirement"]: r[listing["requirement"]],
                report_keys["name"]: context["title"],
                report_keys["kind"]: catalog_layout.SEMANTIC_MODELS_DIR,
            },
        }
    unbuilt = [p for p in models if not p[report_keys["built"]]]
    if unbuilt:
        return "build", {**context, "project": unbuilt[0][report_keys["folder"]], "evidence": unbuilt[0][report_keys["evidence"]]}
    if not reports:
        model, workspace, label = catalog_inventory.deployed_model(Path(found[report_keys["catalog"]]), models[0][report_keys["project"]])
        proposal = {
            report_keys["requirement"]: r[listing["requirement"]],
            report_keys["name"]: context["title"],
            report_keys["kind"]: catalog_layout.INTERACTIVE_REPORTS_DIR,
            report_keys["model"]: model,
            report_keys["workspace"]: workspace,
            report_keys["model_name"]: label,
        }
        words = layout.texts()["catalog_placeholders"]
        return "no_report_project", {
            **context,
            "model": model or words["model"],
            "workspace": workspace or words["workspace"],
            "model_name": label or words["model_name"],
            "next_project": proposal,
        }
    unbuilt = [p for p in reports if not p[report_keys["built"]]]
    if unbuilt:
        return "build", {**context, "project": unbuilt[0][report_keys["folder"]], "evidence": unbuilt[0][report_keys["evidence"]]}


def step(found: dict) -> str:
    key, context = plan(found)
    return _text(key, context)


def _text(key: str, context: dict) -> str:
    texts = next_texts()
    words = {
        "undocumented": "",
        "requirement": "",
        "title": "",
        "project": "",
        "data_source": "",
        "connections": "",
        "model": "",
        "workspace": "",
        "model_name": "",
        "tenant": _tenant(),
        **{k: v for k, v in context.items() if isinstance(v, str)},
    }
    return str(texts.get(key, key)).format(**words)


def _tenant() -> str:
    return catalog_roots.tenant(required=False) or layout.texts()["catalog_placeholders"]["tenant"]


def brief(found: dict, context: dict) -> str | None:
    folder = context.get("project")
    if not folder:
        return None
    names = layout.names()
    root = Path(found[names["catalog_report"]["catalog"]])
    settings = project.settings(Path(folder))
    config_keys = spec = library.spec_keys()[project.PROJECT_FILE]
    project_id = settings.get(config_keys["project"])
    rid = settings.get(spec["requirement"]) or context.get("requirement")
    home = root / catalog_layout.REQUIREMENTS_DIR / rid if rid else None
    ids = settings.get(spec["data_sources"]) or (requirement.named_sources(home) if home and home.is_dir() else [])
    mapping = catalog_mapping.mapping(root)
    tenant = catalog_roots.tenant(required=False)
    profiles = [
        core_connection.home(root, cid) / project.PROFILE_FILE
        for ds in ids
        for cid in catalog_mapping.usable_connections(root, ds, tenant, mapping)
        if summaries.profiled(root, cid)
    ]
    report_project = (
        bool(settings.get(config_keys["model"])) or (root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR / str(project_id)).is_dir()
    )
    return (
        (config.data_root().joinpath(*(datafiles.CATALOG_BRIEF_REPORT if report_project else datafiles.CATALOG_BRIEF)))
        .read_text()
        .format(
            requirement_path=str(home) if home else "(none)",
            source_paths=", ".join(f"`{root / catalog_layout.DATA_SOURCES_DIR / ds}`" for ds in ids) or "(none)",
            profile_paths=", ".join(f"`{p}`" for p in profiles) or "(none yet)",
            project_folder=folder,
            spotultra=str(Path(sys.argv[0]).resolve()),
            model=settings.get(config_keys["model"]) or "(see spotultra.yaml)",
            workspace=settings.get(config_keys["model_workspace"]) or settings.get(config_keys["workspace"]) or "(see spotultra.yaml)",
        )
    )


def report(as_json: bool = False):
    found = state()
    key, context = plan(found)
    following = _text(key, context)
    names = layout.names()
    report_keys = names["catalog_report"]
    if key in ("no_project", "no_report_project"):
        found[report_keys["next_project"]] = context["next_project"]
    if key == "build":
        found[report_keys["build"]] = {report_keys["project"]: context["project"], report_keys["requirement"]: context["requirement"]}
    handoff = brief(found, context) if key == "build" else None
    if as_json:
        return {
            report_keys["instructions"]: steps(),
            report_keys["state"]: found,
            names["result"]["next"]: following,
            **({report_keys["brief"]: handoff} if handoff else {}),
        }
    texts = config.data(*datafiles.MESSAGES_SETUP)["catalog"]
    text = texts["report"].format(
        steps=steps(), state=yaml.safe_dump(found, sort_keys=False, allow_unicode=True, width=names["output"]["yaml_width"]), next=following
    )
    return text + (texts["brief"].format(brief=handoff) if handoff else "")


def _count(folder: Path) -> int:
    return sum(1 for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else 0


def _project_folders(root: Path) -> list[Path]:
    folders = []
    for name in (catalog_layout.SEMANTIC_MODELS_DIR, catalog_layout.INTERACTIVE_REPORTS_DIR):
        parent = root / catalog_layout.PROJECTS_DIR / name
        folders += sorted(p for p in parent.iterdir() if p.is_dir()) if parent.is_dir() else []
    return folders


def register(command) -> None:
    names = layout.names()
    c = command("catalog", project=False)
    c.arg(names["arguments"]["action"], nargs="?", choices=[names["actions"]["init"], names["actions"]["status"]])
    c.arg(instructions.option("force"), action="store_true")


def invoke(args):
    return run(getattr(args, layout.names()["arguments"]["action"]), getattr(args, instructions.dest("force")), getattr(args, instructions.dest("json")))
