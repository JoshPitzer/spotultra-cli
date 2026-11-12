import sys
import uuid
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
from ...core.catalog import pointer as catalog_pointer
from ...core.catalog import roots as catalog_roots
from ...errors import ProjectError, SpotUltraError
from ...service import auth
from ..sources import connection

TEXT_DIR = "catalog"
STEPS_FILE = "steps.md"
NEXT_FILE = "next.yaml"
BRIEF_FILE = "brief.md"
REPORT_BRIEF_FILE = "brief-report.md"
EVIDENCE = f"{project.WORK_DIR}/evidence"

QUESTION = "Where should the SpotUltra catalog go? It is created there as a `{catalog_layout.CATALOG_DIR}` directory: "
NEVER = (
    "Never choose the location yourself, and never pass a path the user did not give you, "
    "even when told to hurry or that the location does not matter: stop and ask."
)


def init(location: str | None, chosen_by_user: bool = False, force: bool = False, ask=None, tenant_id: str | None = None) -> dict:
    if location and not chosen_by_user:
        raise ProjectError(
            "a location on catalog init must be the user's choice: ask them where the SpotUltra catalog should go, "
            f"then pass their answer with `spotultra catalog init --chosen-by-user <location>`. {NEVER}"
        )
    if not location:
        location = _ask_user(ask)
    if tenant_id is not None:
        try:
            selected = str(uuid.UUID(tenant_id))
        except (ValueError, AttributeError, TypeError):
            raise ProjectError("catalog init --tenant requires an Entra tenant ID in GUID form") from None
    else:
        selected = config.section("tenant").get("id") or auth.default_tenant()
    result = catalog_install.create(location, selected, force)
    result["next"] = f"the catalog is at {result['catalog']}; `spotultra catalog status` reports it"
    return result


def _ask_user(ask) -> str:
    interactive = ask is not None or (sys.stdin.isatty() and sys.stdout.isatty())
    if not interactive:
        raise ProjectError(
            "catalog init needs a location, and the user chooses it: ask them where the SpotUltra catalog should go and pass their answer with "
            f"`spotultra catalog init --chosen-by-user <location>`. {NEVER}"
        )
    answer = (ask or input)(QUESTION.format(catalog_layout=catalog_layout)).strip()
    if not answer:
        raise ProjectError("no location given; the SpotUltra catalog was not created")
    return answer


def status(directory: str | None) -> dict:
    root = catalog_roots.resolve(directory, Path.cwd())
    present, gone = catalog_pointer.known()
    others = [str(p) for p in present if p != root]
    return {**catalog_roots.status(root), **({"other_catalogs": others} if others else {}), **({"missing_catalogs": [str(p) for p in gone]} if gone else {})}


def run(action: str | None, location: str | None, chosen_by_user: str | None, force: bool, as_json: bool = False, tenant_id: str | None = None):
    if tenant_id is not None and action != "init":
        raise ProjectError("--tenant selects the tenant for catalog init; `spotultra auth tenant <tenant-id>` changes an existing catalog")
    if action == "init":
        return init(chosen_by_user or location, chosen_by_user is not None, force, tenant_id=tenant_id)
    if action == "status":
        return status(location)
    return report(as_json)


def steps() -> str:
    return (config.data_root() / TEXT_DIR / STEPS_FILE).read_text()


def next_texts() -> dict:
    return yaml.safe_load((config.data_root() / TEXT_DIR / NEXT_FILE).read_text()) or {}


def state() -> dict:
    found = {}
    try:
        root = catalog_roots.resolve(None, Path.cwd())
    except SpotUltraError as e:
        root = None
        found["catalog"] = None
        found["problem"] = str(e)
    if root is not None:
        found["catalog"] = str(root)
        gone = catalog_pointer.known()[1]
        if gone:
            found["missing_catalogs"] = [str(p) for p in gone]
        found["requirements"] = [_requirement_state(root, r) for r in requirement.listing(root)]
        found["data_sources"] = datasource.listing(root)
        mapping = catalog_mapping.mapping(root)
        usable = {cid for ds in mapping for cid in catalog_mapping.usable_connections(root, ds, mapping)}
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
    try:
        signed = auth.status()
        selected = catalog_roots.read(root).get("tenant_id") if root is not None else signed.get("tenant_id")
        found["signed_in"] = signed.get("user") if selected and signed.get("signed_in") and signed.get("tenant_id") == selected else None
    except SpotUltraError as e:
        found["signed_in"] = None
        found["sign_in_problem"] = str(e)
    return found


def _requirement_state(root: Path, listed: dict) -> dict:
    home = root / catalog_layout.REQUIREMENTS_DIR / listed["requirement"]
    mapping = catalog_mapping.mapping(root)
    sources = []
    for ds in requirement.named_sources(home):
        ds_home = root / catalog_layout.DATA_SOURCES_DIR / ds
        record = datasource.record(ds_home) if (ds_home / "data-source.json").is_file() else {}
        documents = len(raw.manifest(ds_home)["documents"]) if (ds_home / raw.RAW_DIR / raw.MANIFEST_FILE).is_file() else 0
        connections = [{"connection": cid, "profile": connection.profiled(root, cid)} for cid in catalog_mapping.usable_connections(root, ds, mapping)]
        sources.append({"data_source": ds, "name": record.get("name") or ds, "connections": connections, "documents": documents})
    projects = {
        kind: [
            {
                "project": pid,
                "folder": str(root / catalog_layout.PROJECTS_DIR / kind / pid),
                "built": (root / catalog_layout.PROJECTS_DIR / kind / pid / EVIDENCE).is_dir(),
            }
            for pid in ids
        ]
        for kind, ids in requirement.projects_of(home).items()
    }
    return {**{k: v for k, v in listed.items() if k != "projects"}, "data_sources": sources, "projects": projects}


def plan(found: dict) -> tuple[str, dict]:
    if not found.get("catalog"):
        return "no_catalog", {}
    if not found.get("signed_in"):
        return "not_signed_in", {}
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
        unconnected = [d["name"] for d in r["data_sources"] if not d["connections"]]
        if unconnected:
            return "no_connection", {**context, "data_source": ", ".join(unconnected)}
        unprofiled = [d for d in r["data_sources"] if not any(c["profile"] for c in d["connections"])]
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
            model, workspace = catalog_inventory.deployed_model(Path(models[0]["folder"]))
            proposal = {
                "requirement": r["requirement"],
                "name": context["title"],
                "kind": catalog_layout.INTERACTIVE_REPORTS_DIR,
                "model": model,
                "workspace": workspace,
            }
            return "no_report_project", {
                **context,
                "model": model or "<deployed model name>",
                "workspace": workspace or "<workspace>",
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
        "tenant": _tenant(),
        **{k: v for k, v in context.items() if isinstance(v, str)},
    }
    return str(texts.get(key, key)).format(**words)


def _tenant() -> str:
    try:
        return config.get("tenant", "id")
    except SpotUltraError:
        return "<tenant>"


def brief(found: dict, context: dict) -> str | None:
    folder = context.get("project")
    if not folder:
        return None
    root = Path(found["catalog"])
    settings = _project_settings(Path(folder))
    rid = settings.get("requirement") or context.get("requirement")
    home = root / catalog_layout.REQUIREMENTS_DIR / rid if rid else None
    ids = settings.get("data_sources") or (requirement.named_sources(home) if home and home.is_dir() else [])
    mapping = catalog_mapping.mapping(root)
    profiles = [
        core_connection.home(root, cid) / project.PROFILE_FILE
        for ds in ids
        for cid in catalog_mapping.usable_connections(root, ds, mapping)
        if connection.profiled(root, cid)
    ]
    report_project = Path(folder).parent.name == catalog_layout.INTERACTIVE_REPORTS_DIR or bool(settings.get("model"))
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
    c.arg("path", nargs="?")
    c.arg("--chosen-by-user", metavar="LOCATION")
    c.arg("--force", action="store_true")
    c.arg("--tenant", dest="tenant_id", metavar="TENANT_ID")


def invoke(args):
    return run(args.action, args.path, args.chosen_by_user, args.force, args.json, tenant_id=args.tenant_id)
