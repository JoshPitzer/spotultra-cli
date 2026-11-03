from .. import config
from ..core import connections as matcher
from ..core import library
from ..errors import ServiceError
from ..service import fabric, powerbi


def plan(workspace: str, model_id: str, preferred: str | None = None) -> list[matcher.Match]:
    settings = config.section("connections")
    formats = {**(settings.get("paths") or {}), **matcher.template_formats(library.sources())}
    return matcher.match(powerbi.datasources(workspace, model_id), fabric.connections(), formats, settings.get("ignore") or [], preferred)


def bind(workspace: str, model_id: str, preferred: str | None = None) -> list[dict]:
    matches = plan(workspace, model_id, preferred)
    missing = [m for m in matches if not m.connection_id]
    if missing:
        lines = "\n".join(f"- {m.type} {m.path}: {m.reason}" for m in missing)
        raise ServiceError(
            "model data sources must use an existing connection; nothing was refreshed or created:\n"
            f"{lines}\nuse a source path equal to an existing connection (`spotultra connections`), or ask an admin to create the connection"
        )
    for m in matches:
        fabric.bind_connection(workspace, model_id, m.connection_id, m.connectivity, m.type, m.path)
    return [{"type": m.type, "path": m.path, "connection": m.connection_name or m.connection_id, "connection_id": m.connection_id} for m in matches]


def bound_ids(bound: list[dict]) -> list[str]:
    return sorted(b.get("connection_id") or "" for b in bound)


def available() -> list[dict]:
    return [
        {
            "name": c.get("displayName"),
            "type": (c.get("connectionDetails") or {}).get("type"),
            "path": (c.get("connectionDetails") or {}).get("path"),
            "id": c.get("id"),
        }
        for c in fabric.connections()
        if c.get("connectivityType") == "ShareableCloud"
    ]
