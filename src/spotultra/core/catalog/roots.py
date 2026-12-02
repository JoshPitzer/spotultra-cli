import json
from pathlib import Path

from ... import config, datafiles, textfiles
from ...errors import NotConfigured, ProjectError
from .. import storage
from . import inventory, layout


def _refusal(name: str, /, **values) -> str:
    return str(config.data(*datafiles.EXCHANGE_INSTRUCTIONS)[layout.REFUSALS_KEY][name]).format(**values)


def read(root: str | Path) -> dict:
    marker = Path(root) / layout.SCAFFOLD_FILE
    try:
        data = json.loads(storage.read_shared(marker))
    except (OSError, ValueError) as e:
        raise ProjectError(layout.messages("roots")["unreadable"].format(marker=marker, error=e)) from None
    if not isinstance(data, dict) or not isinstance(data.get(layout.exchange_names()["scaffold"]["scaffold_version"]), int):
        raise ProjectError(layout.messages("roots")["not_scaffold"].format(marker=marker))
    return data


def data_folder() -> Path:
    try:
        configured = config.get(layout.MCP_SECTION, layout.DATA_ROOT_KEY)
    except NotConfigured:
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
        value = json.loads(storage.read_shared(path)).get(key)
    except (OSError, ValueError, AttributeError):
        value = None
    if not isinstance(value, str) or not value.strip():
        if not required:
            return None
        raise ProjectError(_refusal(layout.NO_TENANT, path=path, key=key))
    return value.strip()


def readme() -> str:
    path = config.data_root().joinpath(*datafiles.SCAFFOLD_CATALOG)
    if not path.exists():
        raise ProjectError(layout.not_found(path))
    return textfiles.read(path)


def status(root: Path) -> dict:
    scaffold = read(root)
    names = layout.exchange_names()
    keys, version = names["catalog_report"], names["scaffold"]["scaffold_version"]
    counts = {name: sum(1 for p in (root / name).iterdir() if p.is_dir()) if (root / name).is_dir() else None for name in layout.DIRS}
    data_sources = root / layout.DATA_SOURCES_DIR
    counts[layout.DATA_SOURCES_DIR] = (
        sum(1 for p in data_sources.iterdir() if p.is_dir() and (p / layout.DATA_SOURCE_FILE).is_file()) if data_sources.is_dir() else None
    )
    deployed = len(inventory.inventory(root)[names["inventory"]["deployed"]]) if (root / layout.INVENTORY_FILE).is_file() else None
    missing = [name for name, n in counts.items() if n is None]
    return {
        keys["catalog"]: str(root),
        version: scaffold[version],
        keys["current_version"]: layout.SCAFFOLD_VERSION,
        keys["counts"]: {name: n for name, n in counts.items() if n is not None},
        keys["deployed"]: deployed,
        **({keys["missing"]: missing} if missing else {}),
    }
