from pathlib import Path

from . import files, names


def listing(root: Path) -> list[dict]:
    keys, manifest, routes = names.result_keys(), names.manifest_keys(), names.rules()["entry"]["routes"]
    found = {origin: files.connectors(folder) for origin, folder in files.folders(root).items()}
    first = next(iter(found))
    rows = []
    for origin, connectors in found.items():
        for kind, entry in sorted(connectors.items()):
            rows.append(
                {
                    keys["connection_type"]: kind,
                    keys["file"]: entry.get(manifest["source"]) if isinstance(entry, dict) else None,
                    keys["route"]: next((route for route, held in routes.items() if isinstance(entry, dict) and any(k in entry for k in held)), None),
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
