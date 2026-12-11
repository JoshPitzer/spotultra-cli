import json
from dataclasses import dataclass
from pathlib import Path

from ... import textfiles
from ...core import connection, library
from ...core.catalog import mapping as catalog_mapping
from ...core.catalog import roots as catalog_roots
from ...core.kit import names as kit_names
from ...core.kit import result as kit_result
from ...core.profiling import entries
from ...core.project import DISCOVERY_DIR, PROFILE_FILE, PROJECT_FILE, WORK_DIR, Project
from ...errors import SpotUltraError
from ...exchange import layout
from ..shared import catalog_context


@dataclass(frozen=True)
class SavedProfile:
    connection_id: str
    _home: Path
    _record: dict
    _path: Path

    @property
    def model_id(self):
        return self._record.get(layout.names()["records"]["model_id"])

    def progress(self) -> str:
        progress, state = layout.texts()["progress"], kit_result.recorded(self._record)
        profiled = self._record.get(layout.names()["connection_record"]["profiled_utc"])
        shown = progress["profile_partial"].format(status=state) if state else ""
        return progress["profile_reused"].format(connection=self.connection_id, path=self._home / PROFILE_FILE, profiled=profiled, state=shown)

    def summary(self) -> dict:
        summary = json.loads(textfiles.read(self._path))
        record = layout.names()["profile_record"]
        if recency := summary.get(record["recency"]):
            summary[record["recency"]] = {record["tables"]: recency[record["tables"]]}
        return summary


def _same_source(source: dict, profiled: dict) -> bool:
    names = layout.names()
    record, compared, params = names["connection_record"], names["profile_source"]["compared"], library.spec_keys()[PROJECT_FILE]["params"]
    held, keys = (profiled[record["source"]], compared["source"]) if record["source"] in profiled else (profiled, compared["template"])

    def plain(given: dict, key: str):
        value = given.get(key)
        return {k: str(v) for k, v in (value or {}).items()} if key == params else value or None

    return isinstance(held, dict) and all(plain(source, key) == plain(held, key) for key in keys)


def _usable_inventory(root: Path, connection_id: str, info: dict) -> bool:
    keys = layout.names()["connection_record"]
    if keys["status"] not in info or info.get(keys["model_id"]):
        return True
    identity = kit_names.kit_settings()["inventory_provenance"]
    if identity["field"] in info:
        return info[identity["field"]] in (identity["current"], identity["opaque"])
    kind, _ = connection.stored_details(root, connection_id)
    entry = entries.entry(root, kind) if kind else None
    return bool(entry and entries.route_of(entry[1]) == layout.names()["profiling_manifest"]["files"])


def find(project: Project, source: dict | None = None) -> SavedProfile | None:
    source = project.source if source is None else source
    if not project.data_sources:
        return None
    try:
        root = catalog_context.root(project)
        mapping = catalog_mapping.mapping(root)
        tenant = catalog_roots.tenant()
    except SpotUltraError:
        return None
    for ds in project.data_sources:
        for connection_id in catalog_mapping.usable_connections(root, ds, tenant, mapping):
            home = connection.home(root, connection_id)
            saved = home / WORK_DIR / DISCOVERY_DIR / layout.names()["work_files"]["profile_json"]
            profile_info = connection.profile(root, connection_id)
            if not saved.is_file() or not profile_info:
                continue
            if not _same_source(source, profile_info) or not _usable_inventory(root, connection_id, profile_info):
                continue
            return SavedProfile(connection_id, home, profile_info, saved)
    return None
