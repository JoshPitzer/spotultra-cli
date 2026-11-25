from ... import config
from ...core import connections as matcher
from ...core import library
from ...core.catalog import mapping as catalog_mapping
from ...core.catalog import roots as catalog_roots
from ...core.project import PROJECT_FILE, Project
from ...errors import ServiceError, SpotUltraError
from ...exchange import instructions, layout, outcomes, runs
from .target import ModelTarget


def plan(data_sources: outcomes.Answers, connections: outcomes.Answers, project: Project) -> list[matcher.Match]:
    listed = data_sources.answer(*layout.item_place("item_connections")) or []
    tenant = connections.answer(layout.names()["downloads"]["connection_list"]) or []
    reasons = {key: layout.texts()["refusals"][name] for key, name in layout.texts()["bind_reasons"].items()}
    keys = library.spec_keys()[PROJECT_FILE]
    names = layout.names()
    return matcher.match(
        listed,
        tenant,
        project.connections,
        named(project),
        members=names["members"],
        keys=keys,
        reasons=reasons,
        signed=names["single_sign_on"],
        recorded=catalog_connections(project),
    )


def named(project: Project) -> str | None:
    if project.connection or not project.data_sources:
        return project.connection
    held = catalog_connections(project)
    return held[0] if len(held) == 1 else None


def catalog_connections(project: Project) -> tuple[str, ...]:
    try:
        root, tenant = catalog_roots.catalog_root(), catalog_roots.tenant()
        return tuple(sorted({cid for ds in project.data_sources for cid in catalog_mapping.usable_connections(root, ds, tenant)}))
    except SpotUltraError:
        return ()


def reads(found: ModelTarget | runs.Later, workspace: str, own: str | None = None) -> list[runs.Ask]:
    item = found.model_id if isinstance(found, ModelTarget) else found
    arguments = layout.tools()["arguments"]
    return [runs.Ask("data_sources", {arguments["workspace"]: workspace, arguments["item"]: item}, own=own), runs.Ask("connections")]


def bind_ask(found: ModelTarget, matches: list[matcher.Match]) -> runs.Ask:
    missing = [m for m in matches if not m.connection_id and not kept(m)]
    if missing:
        lines = config.listed(instructions.text("bind_missing_line", type=m.type, path=m.path, reason=m.reason) for m in missing)
        raise ServiceError(instructions.text("bind_missing", lines=lines))
    keys = layout.tools()["requests"]["bind"]
    bindings = [
        {keys["connection_id"]: m.connection_id, keys["connectivity_type"]: m.connectivity, keys["type"]: m.type, keys["path"]: m.path}
        for m in matches
        if not kept(m)
    ]
    return runs.Ask("bind", found.arguments(), request={keys["bindings"]: bindings}, own=found.own, change=instructions.change("bind", item=found.model_id))


def kept(m: matcher.Match) -> bool:
    return not m.connection_id and bool(m.connectivity)


def bound(matches: list[matcher.Match]) -> list[dict]:
    keys = layout.names()["result"]["binding"]
    return [
        {
            keys["type"]: m.type,
            keys["path"]: m.path,
            keys["connection"]: m.connection_name or m.connection_id or m.reason,
            keys["connection_id"]: m.connection_id,
        }
        for m in matches
    ]


def bound_ids(found: list[dict]) -> list[str]:
    key = layout.names()["result"]["binding"]["connection_id"]
    return sorted(b.get(key) or "" for b in found)
