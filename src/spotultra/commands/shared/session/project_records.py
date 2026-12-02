import json
from pathlib import Path

from .... import textfiles
from ....core.catalog import layout as catalog_layout
from ....core.storage import atomic_json
from ....exchange import layout


def record_keys() -> dict:
    return layout.names()["project_record"]


def project_home(root: Path, kind: str, guid: str) -> Path:
    return root / catalog_layout.PROJECTS_DIR / kind / guid


def project_record(home: Path) -> dict | None:
    try:
        data = json.loads(textfiles.read(home / layout.project_file()))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_project_record(home: Path, guid: str, kind: str, directory: Path, held: dict | None = None) -> Path:
    keys = record_keys()
    home.mkdir(parents=True, exist_ok=True)
    path = home / layout.project_file()
    atomic_json(path, {**(held or {}), keys["project"]: guid, keys["kind"]: kind, keys["directory"]: str(Path(directory).resolve())})
    return path


def recorded_directory(home: Path) -> Path | None:
    found = (project_record(home) or {}).get(record_keys()["directory"])
    return Path(found) if isinstance(found, str) and found else None
