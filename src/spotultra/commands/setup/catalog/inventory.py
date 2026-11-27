from pathlib import Path

from ....core import datasource, project, raw, requirement
from ....core.catalog import inventory as catalog_inventory
from ....core.catalog import layout as catalog_layout
from ....core.catalog import mapping as catalog_mapping
from ....core.catalog import naming as catalog_naming
from ....core.catalog import roots as catalog_roots
from ....exchange import layout
from ...shared.session import project_records
from ...sources.connection import summaries


def evidence(home: Path) -> Path:
    return project.evidence_folder(project_records.recorded_directory(home) or home)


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


def _count(folder: Path) -> int:
    return sum(1 for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else 0


def _project_folders(root: Path) -> list[Path]:
    folders = []
    for name in (catalog_layout.SEMANTIC_MODELS_DIR, catalog_layout.INTERACTIVE_REPORTS_DIR):
        parent = root / catalog_layout.PROJECTS_DIR / name
        folders += sorted(p for p in parent.iterdir() if p.is_dir()) if parent.is_dir() else []
    return folders
