import json
from pathlib import Path

from ... import config
from ...errors import ConfigError, ProjectError
from . import inventory, layout


def _refusal(name: str, /, **values) -> str:
    return str(config.data(*layout.EXCHANGE_TEXTS)[layout.REFUSALS_KEY][name]).format(**values)


def read(root: str | Path) -> dict:
    marker = Path(root) / layout.SCAFFOLD_FILE
    try:
        data = json.loads(marker.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{marker}: unreadable scaffold: {e}") from None
    if not isinstance(data, dict) or not isinstance(data.get("scaffold_version"), int):
        raise ProjectError(f"{marker}: expected a scaffold with scaffold_version")
    return data


def data_folder() -> Path:
    try:
        configured = config.get(layout.MCP_SECTION, layout.DATA_ROOT_KEY)
    except ConfigError:
        raise ProjectError(_refusal(layout.NOT_SET_UP, detail=_refusal(layout.NO_DATA_ROOT, settings=config.installed()))) from None
    return Path(configured).expanduser().resolve()


def catalog_folder() -> Path:
    data = data_folder()
    root = data / config.section(layout.MCP_SECTION)[layout.CATALOG_KEY]
    if not root.is_dir():
        raise ProjectError(_refusal(layout.NOT_SET_UP, detail=_refusal(layout.NO_CATALOG, data_root=data, catalog=root.name)))
    return root


def catalog_root(required: bool = True) -> Path | None:
    try:
        root = catalog_folder()
    except ProjectError:
        if required:
            raise
        return None
    if not (root / layout.SCAFFOLD_FILE).is_file():
        if required:
            raise ProjectError(_refusal(layout.NO_SCAFFOLD, catalog=root))
        return None
    return root


def tenant(required: bool = True) -> str | None:
    mcp = config.section(layout.MCP_SECTION)
    path = data_folder() / str(mcp[layout.TENANT_FILE_KEY])
    key = str(mcp[layout.TENANT_KEY])
    try:
        value = json.loads(path.read_text()).get(key)
    except (OSError, ValueError, AttributeError):
        value = None
    if not isinstance(value, str) or not value.strip():
        if not required:
            return None
        raise ProjectError(_refusal(layout.NO_TENANT, path=path, key=key))
    return value.strip()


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
        "counts": {name: n for name, n in counts.items() if n is not None},
        "deployed": deployed,
        **({"missing": missing} if missing else {}),
    }
