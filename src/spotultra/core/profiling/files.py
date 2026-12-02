import json
from pathlib import Path

from ...errors import ProjectError
from .. import storage
from ..catalog import layout
from . import names


def home(root: Path) -> Path:
    return root / layout.PROFILING_DIR


def folders(root: Path) -> dict[str, Path]:
    return {origin: home(root) / origin for origin in (layout.PROFILING_USER_DIR, layout.PROFILING_SHIPPED_DIR)}


def user_folder(root: Path) -> Path:
    return folders(root)[layout.PROFILING_USER_DIR]


def manifest_path(folder: Path) -> Path:
    return folder / layout.PROFILING_MANIFEST


def source_path(folder: Path, name: str) -> Path:
    return folder / f"{name}{layout.PROFILING_EXTENSION}"


def read(path: Path) -> dict:
    try:
        data = json.loads(storage.read_shared(path))
    except (OSError, ValueError) as e:
        raise ProjectError(names.file_problem(path, names.messages()["unreadable"].format(error=e))) from None
    if not isinstance(data, dict):
        raise ProjectError(names.file_problem(path, names.messages()["not_mapping"]))
    return data


def connectors(folder: Path) -> dict:
    path = manifest_path(folder)
    return connectors_in(path, read(path))


def connectors_in(path: Path, data: dict) -> dict:
    found = data.get(names.manifest_keys()["connectors"])
    if not isinstance(found, dict):
        raise ProjectError(names.problem(path, names.manifest_keys()["connectors"], names.messages()["not_mapping"]))
    return found


def sources(folder: Path) -> list[str]:
    manifest = manifest_path(folder)
    return sorted(p.stem for p in folder.glob(f"*{layout.PROFILING_EXTENSION}") if p != manifest and p.is_file())
