from dataclasses import dataclass


@dataclass(frozen=True)
class Match:
    type: str
    path: str
    connection_id: str | None
    connection_name: str | None
    connectivity: str | None
    reason: str = ""


def template_formats(templates: dict[str, dict]) -> dict[str, str]:
    found = {}
    for template in templates.values():
        connection = template.get("connection") if isinstance(template, dict) else None
        if isinstance(connection, dict) and connection.get("type") and connection.get("path"):
            found[str(connection["type"])] = str(connection["path"])
    return found


def source_path(datasource: dict, formats: dict[str, str]) -> str | None:
    template = formats.get(datasource.get("datasourceType") or "")
    if not template:
        return None
    try:
        return template.format(**(datasource.get("connectionDetails") or {}))
    except KeyError:
        return None


def normalize(path: str, ignore: list[str]) -> str:
    text = str(path).strip().lower()
    for token in ignore:
        text = text.replace(token.lower(), "")
    return text.rstrip("/")


def match(
    datasources: list[dict],
    connections: list[dict],
    formats: dict[str, str],
    ignore: list[str],
    preferred: str | None = None,
    *,
    members: dict,
    reasons: dict,
) -> list[Match]:
    results = []
    named = next((c for c in connections if preferred and c.get(members["connection_id"]) == preferred), None)
    for ds in datasources:
        kind = ds.get(members["datasource_type"]) or members["datasource_unknown"]
        path = source_path(ds, formats)
        if preferred:
            results.append(_named(kind, path, named, preferred, members, reasons))
            continue
        if path is None:
            results.append(Match(kind, str(ds.get(members["connection_details"]) or {}), None, None, None, reasons["no_format"].format(type=kind)))
            continue
        target = normalize(path, ignore)
        candidates = [c for c in connections if _details(c, members).get(members["details_type"]) == kind and _same(c, target, ignore, members)]
        shared = [c for c in candidates if c.get(members["connectivity"]) == members["connectivity_shared"]]
        chosen = shared or candidates
        if len(chosen) == 1:
            results.append(_bound(kind, path, chosen[0], members))
        elif not chosen:
            results.append(Match(kind, path, None, None, None, reasons["no_match"]))
        else:
            names = ", ".join(f"{c.get(members['connection_name']) or c[members['connection_id']]}" for c in chosen)
            results.append(Match(kind, path, None, None, None, reasons["several_match"].format(names=names)))
    return results


def _details(connection: dict, members: dict) -> dict:
    return connection.get(members["connection_details"]) or {}


def _same(connection: dict, target: str, ignore: list[str], members: dict) -> bool:
    return normalize(_details(connection, members).get(members["details_path"], ""), ignore) == target


def _bound(kind: str, path: str, connection: dict, members: dict) -> Match:
    return Match(kind, path, connection[members["connection_id"]], connection.get(members["connection_name"]), connection.get(members["connectivity"]))


def _named(kind: str, path: str | None, named: dict | None, preferred: str, members: dict, reasons: dict) -> Match:
    if named is None:
        return Match(kind, path or "", None, None, None, reasons["named_unlisted"].format(connection=preferred))
    if path is not None:
        return _bound(kind, path, named, members)
    details = _details(named, members)
    return _bound(details.get(members["details_type"]) or kind, details.get(members["details_path"]) or "", named, members)
