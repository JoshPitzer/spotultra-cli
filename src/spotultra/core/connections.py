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
    datasources: list[dict], connections: list[dict], formats: dict[str, str], ignore: list[str], preferred: str | None = None, *, id_member: str
) -> list[Match]:
    results = []
    for ds in datasources:
        kind = ds.get("datasourceType") or "unknown"
        path = source_path(ds, formats)
        if path is None:
            details = ds.get("connectionDetails") or {}
            fields = ", ".join(f"{{{k}}}" for k in details) or "its connectionDetails fields"
            results.append(
                Match(
                    kind,
                    str(details),
                    None,
                    None,
                    None,
                    f"no connection path format for {kind}: add `connection: {{type: {kind}, path: <format over {fields}>}}` to the source template",
                )
            )
            continue
        target = normalize(path, ignore)
        candidates = [
            c
            for c in connections
            if (c.get("connectionDetails") or {}).get("type") == kind and normalize((c.get("connectionDetails") or {}).get("path", ""), ignore) == target
        ]
        if preferred:
            candidates = [c for c in candidates if c.get(id_member) == preferred]
        shared = [c for c in candidates if c.get("connectivityType") == "ShareableCloud"]
        chosen = shared or candidates
        if len(chosen) == 1:
            c = chosen[0]
            results.append(Match(kind, path, c["id"], c.get("displayName"), c.get("connectivityType")))
        elif not chosen:
            results.append(Match(kind, path, None, None, None, "no existing connection with this path"))
        else:
            names = ", ".join(f"{c.get('displayName') or c['id']}" for c in chosen)
            results.append(Match(kind, path, None, None, None, f"several connections match ({names}); set `connection` in spotultra.yaml"))
    return results
