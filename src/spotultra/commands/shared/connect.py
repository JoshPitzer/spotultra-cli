from ... import config
from ...core import connections as matcher
from ...core import library
from ...core.catalog import mapping as catalog_mapping
from ...core.catalog import roots as catalog_roots
from ...core.project import Project
from ...errors import ServiceError, SpotUltraError
from ...exchange import instructions, layout, outcomes, runs
from .target import ModelTarget


def plan(data_sources: outcomes.Answers, connections: outcomes.Answers, preferred: str | None = None) -> list[matcher.Match]:
    settings = config.section("connections")
    formats = {**(settings.get("paths") or {}), **matcher.template_formats(library.sources())}
    listed = data_sources.answer(*layout.item_place("data_sources")) or []
    tenant = connections.answer(layout.names()["downloads"]["connection_list"]) or []
    reasons = {key: layout.texts()["refusals"][name] for key, name in layout.texts()["bind_reasons"].items()}
    return matcher.match(listed, tenant, formats, settings.get("ignore") or [], preferred, members=layout.names()["members"], reasons=reasons)


def named(project: Project) -> str | None:
    if project.connection or not project.data_sources:
        return project.connection
    try:
        root, tenant = catalog_roots.catalog_root(), catalog_roots.tenant()
        held = {cid for ds in project.data_sources for cid in catalog_mapping.usable_connections(root, ds, tenant)}
    except SpotUltraError:
        return None
    return next(iter(held)) if len(held) == 1 else None


def reads(found: ModelTarget | runs.Later, workspace: str, own: str | None = None) -> list[runs.Ask]:
    item = found.model_id if isinstance(found, ModelTarget) else found
    return [runs.Ask("data_sources", {"workspace": workspace, "item": item}, own=own), runs.Ask("connections")]


def bind_ask(found: ModelTarget, matches: list[matcher.Match]) -> runs.Ask:
    missing = [m for m in matches if not m.connection_id]
    if missing:
        lines = "\n".join(instructions.text("bind_missing_line", type=m.type, path=m.path, reason=m.reason) for m in missing)
        raise ServiceError(instructions.text("bind_missing", lines=lines))
    keys = layout.tools()["requests"]["bind"]
    bindings = [
        {keys["connection_id"]: m.connection_id, keys["connectivity_type"]: m.connectivity, keys["type"]: m.type, keys["path"]: m.path} for m in matches
    ]
    return runs.Ask("bind", found.arguments(), request={keys["bindings"]: bindings}, own=found.own, change=instructions.change("bind", item=found.model_id))


def bound(matches: list[matcher.Match]) -> list[dict]:
    keys = layout.names()["result"]["binding"]
    return [
        {keys["type"]: m.type, keys["path"]: m.path, keys["connection"]: m.connection_name or m.connection_id, keys["connection_id"]: m.connection_id}
        for m in matches
    ]


def bound_ids(found: list[dict]) -> list[str]:
    key = layout.names()["result"]["binding"]["connection_id"]
    return sorted(b.get(key) or "" for b in found)
