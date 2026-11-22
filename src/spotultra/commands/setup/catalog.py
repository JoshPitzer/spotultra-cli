import sys
from pathlib import Path

import yaml

from ... import config
from ...core import connection as core_connection
from ...core import datasource, project, raw, requirement
from ...core.catalog import install as catalog_install
from ...core.catalog import inventory as catalog_inventory
from ...core.catalog import layout as catalog_layout
from ...core.catalog import mapping as catalog_mapping
from ...core.catalog import naming as catalog_naming
from ...core.catalog import roots as catalog_roots
from ...exchange import layout
from ..shared import session
from ..sources import connection

TEXT_DIR = "catalog"
STEPS_FILE = "steps.md"
NEXT_FILE = "next.yaml"
BRIEF_FILE = "brief.md"
REPORT_BRIEF_FILE = "brief-report.md"
EVIDENCE = f"{project.WORK_DIR}/evidence"


def init(force: bool = False) -> dict:
    result = catalog_install.create(force)
    result["next"] = f"the catalog is at {result['catalog']}; `spotultra catalog status` reports it"
    return result


def status() -> dict:
    return catalog_roots.status(catalog_roots.catalog_root())


def run(action: str | None, force: bool, as_json: bool = False):
    if action == "init":
        return init(force)
    if action == "status":
        return status()
    return report(as_json)


def steps() -> str:
    return (config.data_root() / TEXT_DIR / STEPS_FILE).read_text()


def next_texts() -> dict:
    return yaml.safe_load((config.data_root() / TEXT_DIR / NEXT_FILE).read_text()) or {}


def state() -> dict:
    found = {}
    catalog_roots.catalog_folder()
    root = catalog_roots.catalog_root(required=False)
    if root is None:
        found["catalog"] = None
    else:
        tenant = catalog_roots.tenant(required=False)
        found["catalog"] = str(root)
        report_keys = layout.names()["catalog_report"]
        found[report_keys["requirements"]] = [_requirement_state(root, r, tenant) for r in requirement.listing(root)]
        found[report_keys["data_sources"]] = datasource.listing(root, tenant)
        mapping = catalog_mapping.mapping(root)
        usable = {cid for ds in mapping for cid in catalog_mapping.usable_connections(root, ds, tenant, mapping)}
        found["connections"] = [
            {k: c.get(k) for k in ("connection", "name", "type", "path", "templates", "probe", "profile", "data_source")}
            for c in connection.listing(root)
            if c["connection"] in usable
        ]
        found["projects"] = {
            name: _count(root / catalog_layout.PROJECTS_DIR / name) for name in (catalog_layout.SEMANTIC_MODELS_DIR, catalog_layout.INTERACTIVE_REPORTS_DIR)
        }
        registered = {p["folder"] for r in found["requirements"] for kind in r["projects"].values() for p in kind}
        orphans = [str(p) for p in _project_folders(root) if str(p) not in registered]
        if orphans:
            found["unregistered_projects"] = orphans
        found["deployed"] = catalog_inventory.inventory(root)["deployed"]
        found["naming"] = {"file": str(catalog_naming.naming_path(root)), **catalog_naming.naming(root)}
    return found


def _requirement_state(root: Path, listed: dict, tenant: str | None) -> dict:
    home = root / catalog_layout.REQUIREMENTS_DIR / listed["requirement"]
    mapping = catalog_mapping.mapping(root)
    report_keys = layout.names()["catalog_report"]
    sources = []
    for ds in requirement.named_sources(home):
        ds_home = root / catalog_layout.DATA_SOURCES_DIR / ds
        record = datasource.record(ds_home) if (ds_home / "data-source.json").is_file() else {}
        documents = len(raw.manifest(ds_home)["documents"]) if (ds_home / raw.RAW_DIR / raw.MANIFEST_FILE).is_file() else 0
        connections = [
            {report_keys["connection"]: cid, report_keys["profile"]: connection.profiled(root, cid)}
            for cid in catalog_mapping.usable_connections(root, ds, tenant, mapping)
        ]
        sources.append(
            {
                "data_source": ds,
                "name": record.get("name") or ds,
                "connections": connections,
                report_keys["no_connection"]: catalog_mapping.no_connection(root, ds, mapping),
                "documents": documents,
            }
        )
    projects = {
        kind: [
            {
                "project": pid,
                report_keys["folder"]: str(session.recorded_directory(session.project_home(root, kind, pid)) or session.project_home(root, kind, pid)),
                report_keys["built"]: (session.project_home(root, kind, pid) / EVIDENCE).is_dir(),
            }
            for pid in ids
        ]
        for kind, ids in requirement.projects_of(home).items()
    }
    return {**{k: v for k, v in listed.items() if k != "projects"}, "data_sources": sources, "projects": projects}


def plan(found: dict) -> tuple[str, dict]:
    if not found.get("catalog"):
        return "no_catalog", {}
    if not found.get("requirements"):
        return "no_requirement", {}
    for r in found["requirements"]:
        context = {"requirement": r["requirement"], "title": r.get("name") or r["requirement"]}
        if not r.get("documents"):
            return "no_raw", context
        if not r.get("name"):
            return "no_overview", context
        if not r["data_sources"]:
            return "no_data_source", context
        needing = [d for d in r["data_sources"] if not d[layout.names()["catalog_report"]["no_connection"]]]
        unconnected = [d["name"] for d in needing if not d["connections"]]
        if unconnected:
            return "no_connection", {**context, "data_source": ", ".join(unconnected)}
        unprofiled = [d for d in needing if not any(c["profile"] for c in d["connections"])]
        if unprofiled:
            return "no_profile", {
                **context,
                "data_source": unprofiled[0]["name"],
                "connections": ", ".join(c["connection"] for c in unprofiled[0]["connections"]),
            }
        undocumented = [d["name"] for d in r["data_sources"] if not d["documents"]]
        if undocumented:
            return "no_source_documentation", {**context, "undocumented": ", ".join(undocumented)}
        models, reports = r["projects"][catalog_layout.SEMANTIC_MODELS_DIR], r["projects"][catalog_layout.INTERACTIVE_REPORTS_DIR]
        if not models:
            return "no_project", {
                **context,
                "next_project": {"requirement": r["requirement"], "name": context["title"], "kind": catalog_layout.SEMANTIC_MODELS_DIR},
            }
        unbuilt = [p for p in models if not p["built"]]
        if unbuilt:
            return "build", {**context, "project": unbuilt[0]["folder"]}
        if not reports:
            report_keys = layout.names()["catalog_report"]
            model, workspace, label = catalog_inventory.deployed_model(Path(found[report_keys["catalog"]]), models[0][report_keys["project"]])
            proposal = {
                "requirement": r["requirement"],
                "name": context["title"],
                "kind": catalog_layout.INTERACTIVE_REPORTS_DIR,
                "model": model,
                "workspace": workspace,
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
        unbuilt = [p for p in reports if not p["built"]]
        if unbuilt:
            return "build", {**context, "project": unbuilt[0]["folder"]}
    return "built", {}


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
    root = Path(found["catalog"])
    settings = _project_settings(Path(folder))
    config_keys = layout.names()["project_config"]
    project_id = settings.get(config_keys["project"])
    rid = settings.get("requirement") or context.get("requirement")
    home = root / catalog_layout.REQUIREMENTS_DIR / rid if rid else None
    ids = settings.get("data_sources") or (requirement.named_sources(home) if home and home.is_dir() else [])
    mapping = catalog_mapping.mapping(root)
    tenant = catalog_roots.tenant(required=False)
    profiles = [
        core_connection.home(root, cid) / project.PROFILE_FILE
        for ds in ids
        for cid in catalog_mapping.usable_connections(root, ds, tenant, mapping)
        if connection.profiled(root, cid)
    ]
    report_project = (
        bool(settings.get(config_keys["model"])) or (root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR / str(project_id)).is_dir()
    )
    return (
        (config.data_root() / TEXT_DIR / (REPORT_BRIEF_FILE if report_project else BRIEF_FILE))
        .read_text()
        .format(
            requirement_path=str(home) if home else "(none)",
            source_paths=", ".join(f"`{root / catalog_layout.DATA_SOURCES_DIR / ds}`" for ds in ids) or "(none)",
            profile_paths=", ".join(f"`{p}`" for p in profiles) or "(none yet)",
            project_folder=folder,
            spotultra=str(Path(sys.argv[0]).resolve()),
            model=settings.get("model") or "(see spotultra.yaml)",
            workspace=settings.get("model_workspace") or settings.get("workspace") or "(see spotultra.yaml)",
        )
    )


def _project_settings(folder: Path) -> dict:
    path = folder / project.PROJECT_FILE
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def report(as_json: bool = False):
    found = state()
    key, context = plan(found)
    following = _text(key, context)
    if key in ("no_project", "no_report_project"):
        found["next_project"] = context["next_project"]
    if key == "build":
        found["build"] = {"project": context["project"], "requirement": context["requirement"]}
    handoff = brief(found, context) if key == "build" else None
    if as_json:
        return {"instructions": steps(), "state": found, "next": following, **({"brief": handoff} if handoff else {})}
    text = steps() + "\n## State\n\n" + yaml.safe_dump(found, sort_keys=False, allow_unicode=True, width=200) + "\n## Next\n\n" + following + "\n"
    return text + ("\n## Brief\n\n" + handoff if handoff else "")


def _count(folder: Path) -> int:
    return sum(1 for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else 0


def _project_folders(root: Path) -> list[Path]:
    folders = []
    for name in (catalog_layout.SEMANTIC_MODELS_DIR, catalog_layout.INTERACTIVE_REPORTS_DIR):
        parent = root / catalog_layout.PROJECTS_DIR / name
        folders += sorted(p for p in parent.iterdir() if p.is_dir()) if parent.is_dir() else []
    return folders


def register(command) -> None:
    c = command("catalog", project=False)
    c.arg("action", nargs="?", choices=["init", "status"])
    c.arg("--force", action="store_true")


def invoke(args):
    return run(args.action, args.force, args.json)
