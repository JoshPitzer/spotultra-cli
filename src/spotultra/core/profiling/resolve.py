from pathlib import Path

from ...errors import ProjectError
from . import files, names


def locate(root: Path, name: str, taken: tuple = ()) -> Path | None:
    for folder in files.folders(root).values():
        path = files.source_path(folder, name)
        if path.is_file() and path not in taken:
            return path
    return None


def chain(root: Path, name: str) -> tuple[dict, list[tuple[Path, dict]]]:
    extends, paths, owns = names.keys()["extends"], [], []
    current = name
    while current is not None:
        path = locate(root, current, tuple(paths))
        if path is None:
            text = names.messages()["cycle" if locate(root, current) else "no_file"].format(
                name=current, folders=names.listed(str(p) for p in files.folders(root).values())
            )
            raise ProjectError(names.problem(paths[-1], extends, text) if paths else names.file_problem(name, text))
        own = files.read(path)
        paths.append(path)
        owns.append((path, own))
        current = own.get(extends)
        if current is not None and not isinstance(current, str):
            raise ProjectError(names.problem(path, extends, names.messages()["wrong_type"].format(type=names.rules()["file"]["extends"])))
    merged: dict = {}
    for _, own in reversed(owns):
        merged = merge(merged, {k: v for k, v in own.items() if k != extends})
    return merged, owns


def merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, value in over.items():
        out[key] = merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out
