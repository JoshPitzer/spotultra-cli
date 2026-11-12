import json
import os
import platform
from pathlib import Path

from ... import config
from ...errors import ProjectError
from .. import storage
from . import inventory, layout, pointer


def host_os() -> str:
    return layout.HOST_SYSTEMS.get(platform.system(), platform.system().lower())


def read(root: str | Path) -> dict:
    marker = Path(root) / layout.SCAFFOLD_FILE
    try:
        data = json.loads(marker.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{marker}: unreadable scaffold: {e}") from None
    if not isinstance(data, dict) or not isinstance(data.get("scaffold_version"), int):
        raise ProjectError(f"{marker}: expected a scaffold with scaffold_version")
    return data


def set_tenant(root: Path, tenant_id: str) -> dict:
    with storage.lock(root / ".scaffold.lock"):
        data = read(root)
        data["tenant_id"] = tenant_id
        storage.atomic_json(root / layout.SCAFFOLD_FILE, data)
    return data


def find(start: str | Path) -> Path | None:
    here = Path(start).expanduser().resolve()
    for candidate in (here, *here.parents):
        if (candidate / layout.SCAFFOLD_FILE).is_file():
            return candidate
        if (candidate / layout.CATALOG_DIR / layout.SCAFFOLD_FILE).is_file():
            return candidate / layout.CATALOG_DIR
    return None


def resolve(explicit: str | Path | None = None, start: str | Path | None = None, required: bool = True, remember: bool = True) -> Path | None:
    for candidate in (explicit, os.environ.get(layout.CATALOG_ENV)):
        if candidate:
            root = Path(candidate).expanduser().resolve()
            if not (root / layout.SCAFFOLD_FILE).is_file():
                raise ProjectError(f"{root} is not a SpotUltra catalog ({layout.SCAFFOLD_FILE} missing): {layout.ASK}")
            return _seen(root) if remember else root
    found = find(start or Path.cwd())
    if found:
        return _seen(found) if remember else found
    present, gone = pointer.known()
    if present:
        return present[0]
    if not required:
        return None
    missing = f" (remembered but no longer present: {', '.join(str(p) for p in gone)})" if gone else ""
    raise ProjectError(f"no SpotUltra catalog found{missing}: {layout.ASK}")


def _seen(root: Path) -> Path:
    if root not in pointer.known()[0]:
        pointer.remember(root)
    return root


def root_for(project_dir: Path, requirement: str | None = None) -> Path | None:
    try:
        root = resolve(None, project_dir) if requirement else find(project_dir)
    except ProjectError:
        return None
    if root is None or not (requirement or root.resolve() in project_dir.resolve().parents):
        return None
    return root


def root_of(project_dir: Path, requirement: str | None = None) -> Path:
    root = root_for(project_dir, requirement)
    if root is None:
        raise ProjectError(
            f"{project_dir} is not in a SpotUltra catalog: a project lives inside the catalog's {layout.PROJECTS_DIR}/ tree, "
            f"where `spotultra init --requirement <id>` creates it; `spotultra catalog` says where the catalog is"
        )
    return root


def readme() -> str:
    path = config.data_root() / "scaffold" / layout.TEMPLATE_FILE
    if not path.exists():
        raise ProjectError(f"scaffold text missing: {path}")
    return path.read_text()


def status(root: Path) -> dict:
    scaffold = read(root)
    counts = {name: sum(1 for p in (root / name).iterdir() if p.is_dir()) if (root / name).is_dir() else None for name in layout.DIRS}
    data_sources = root / layout.DATA_SOURCES_DIR
    counts[layout.DATA_SOURCES_DIR] = (
        sum(1 for p in data_sources.iterdir() if p.is_dir() and (p / "data-source.json").is_file()) if data_sources.is_dir() else None
    )
    deployed = len(inventory.inventory(root)["deployed"]) if (root / layout.INVENTORY_FILE).is_file() else None
    missing = [name for name, n in counts.items() if n is None]
    return {
        "catalog": str(root),
        "scaffold_version": scaffold["scaffold_version"],
        "current_version": layout.SCAFFOLD_VERSION,
        "tenant_id": scaffold.get("tenant_id"),
        "counts": {name: n for name, n in counts.items() if n is not None},
        "deployed": deployed,
        **({"missing": missing} if missing else {}),
    }
