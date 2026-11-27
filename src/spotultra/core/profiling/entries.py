from pathlib import Path

from . import files, names


def listing(root: Path) -> list[dict]:
    keys, manifest = names.result_keys(), names.manifest_keys()
    found = {origin: files.connectors(folder) for origin, folder in files.folders(root).items()}
    first = next(iter(found))
    rows = []
    for origin, connectors in found.items():
        for kind, entry in sorted(connectors.items()):
            rows.append(
                {
                    keys["connection_type"]: kind,
                    keys["file"]: entry.get(manifest["source"]) if isinstance(entry, dict) else None,
                    keys["route"]: route_of(entry),
                    keys["origin"]: origin,
                    keys["proven"]: bool(entry.get(manifest["proven"])) if isinstance(entry, dict) else False,
                    keys["in_use"]: origin == first or kind not in found[first],
                }
            )
    return sorted(rows, key=lambda row: row[keys["connection_type"]])


def entry(root: Path, kind: str) -> tuple[str, dict] | None:
    for origin, folder in files.folders(root).items():
        found = files.connectors(folder).get(kind)
        if isinstance(found, dict):
            return origin, found
    return None


def route_of(entry) -> str | None:
    routes = names.rules()["entry"]["routes"]
    return next((route for route, held in routes.items() if isinstance(entry, dict) and any(key in entry for key in held)), None)


def forms(entry: dict) -> list | None:
    found = entry.get(names.manifest_keys()["files"])
    return found if isinstance(found, list) else None


def structure(root: Path, name: str) -> tuple[Path, dict] | None:
    for folder in files.folders(root).values():
        path = files.manifest_path(folder)
        found = files.read(path).get(names.manifest_keys()["structures"])
        if isinstance(found, dict) and isinstance(found.get(name), dict):
            return path, found[name]
    return None


def contents(root: Path, entry: dict) -> list[str]:
    _, held = structure(root, entry[names.manifest_keys()["structure"]])
    return list(held)
