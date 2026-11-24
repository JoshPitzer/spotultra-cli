from ....core.catalog.layout import MODEL_KIND
from ....core.project import Project
from ....exchange import layout
from .. import connect, state, target
from .refreshing import record_refresh, refresh_ask, refreshed


def bind_and_refresh(
    project: Project,
    work: target.Work,
    found: target.ModelTarget,
    matches: list,
    rebind: bool,
    refresh: bool,
    kind: str = MODEL_KIND,
    bind_empty: bool = True,
    full_tables: list[str] | None = None,
    fingerprints: dict[str, str] | None = None,
) -> dict:
    if not (rebind or refresh):
        return {}
    binds = rebind and (bind_empty or any(not connect.kept(m) for m in matches))
    asks = ([connect.bind_ask(found, matches)] if binds else []) + ([refresh_ask(found, full_tables)] if refresh else [])
    answers = work.round(asks) if asks else []
    result = {}
    keys, records = layout.names()["result"], layout.names()["records"]
    if rebind:
        result[keys["connections"]] = connect.bound(matches)
        ids = connect.bound_ids(result[keys["connections"]])
        recorded = {records["connection_setting"]: connect.named(project), records["connection_ids"]: ids}
        if binds:
            work.apply(answers[0].ok(), lambda: state.record(project, kind, **recorded))
        else:
            state.record(project, kind, **recorded)
    if refresh:
        result[keys["refresh"]] = refreshed(answers[-1])
        if full_tables:
            result[keys["full_refresh"]] = full_tables
        work.apply(answers[-1], lambda: record_refresh(project, result[keys["refresh"]], kind, fingerprints))
    return result
