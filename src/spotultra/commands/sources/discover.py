import json
from collections.abc import Callable
from functools import partial
from pathlib import Path

from ... import config, datafiles
from ...core import connection, naming, pbip, settings
from ...core.catalog import mapping as catalog_mapping
from ...core.catalog import roots as catalog_roots
from ...core.catalog.layout import DISCOVERY_KIND
from ...core.discovery import draft, joins, models, profile, render
from ...core.kit import result as kit_result
from ...core.model import tmdl
from ...core.project import DISCOVERY_DIR, MODEL_FILE, PROFILE_FILE, WORK_DIR, Project, resolve_source, resolve_sources
from ...errors import ProjectError, ServiceError, SpotUltraError
from ...exchange import instructions, layout, requests, runs
from ..develop import guide
from ..shared import connect, state, target
from ..shared.publish import bind_refresh, deploying, navigation
from ..shared.session import command_run, opening, output


def _source_keys() -> dict:
    return config.data(*datafiles.PROJECT_SPEC_KEYS)["spotultra.yaml"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_SOURCES)["discover"]


def _profile_json() -> str:
    return layout.names()["work_files"]["profile_json"]


def run(project: Project, work: target.Work, log: Callable[[str], None] = print, replace: dict | None = None, into: Path | None = None) -> dict:
    target.refuse_model_commands(project, "discover")
    if len(project.sources) > 1:
        return _merged(project, log)
    source = resolve_source(project)
    folder_work = project.work / DISCOVERY_DIR
    workspace = project.workspace
    name = naming.item(DISCOVERY_KIND, project.dir, project.name, project.requirement)
    sample_rows = _limit(source)
    navigate = navigation.model_source(project)["navigate"]
    listing = models.listing(name, source)

    def profiling(listed: list[dict]):
        return models.profiling(name, source, sample_rows, listed, [navigate(*split(source, row)) for row in listed])

    names = layout.names()
    records, choices = names["records"], names["decision"]["profile_choices"]
    decided = work.decide(names["decisions"]["profile"], lambda: _profile(project, workspace, listing, profiling, folder_work))
    if decided == choices["reuse"]:
        reused = _reuse(project, source, folder_work, log, into)
        if reused:
            return reused
    result = {}
    known = state.item(project, DISCOVERY_KIND)
    if decided in (choices["resume_list"], choices["resume_profile"]):
        model_id = str(known[records["item_id"]])
        refresh_key = work.decide(names["decisions"]["profile_refresh"], lambda: _known_refresh(known))
        result[names["result"]["resumed"]] = instructions.text("discover_resumed", refresh=refresh_key)
        log(result[names["result"]["resumed"]])
    if decided == choices["resume_profile"]:
        listed, freshness = known[records["listed"]], known[records["freshness"]]
        tmdl.write(profiling(listed), folder_work)
    else:
        if decided == choices["resume_list"]:
            tmdl.write(listing, folder_work)
        else:
            model_id, refresh_key = _pass(project, work, listing, folder_work, replace, None, log)
        listed, freshness = _listed(project, work, target.ModelTarget(workspace, model_id, DISCOVERY_KIND), source)
        if listed:
            model_id, refresh_key = _pass(project, work, profiling(listed), folder_work, None, names["decisions"]["profile_deploy"], log)
    found = target.ModelTarget(workspace, model_id, DISCOVERY_KIND)
    profiles, summary = profiled(project, work, found, source, listed, freshness, log)
    summary[records["model_id"]] = model_id
    recency = profile.recency(profiles, int(settings.rules(project.dir, project.requirement, project.report_template)["recency"]["gap_days"]))
    if recency:
        summary[names["profile_record"]["recency"]] = recency
    state.record(project, DISCOVERY_KIND, **{records["profiled_refresh_id"]: refresh_key})
    keys = names["profile_record"]
    unreadable = [instructions.text("discover_unreadable", name=u[keys["name"]], error=_failures(u, keys)) for u in summary[keys["unreadable"]]]
    for line in unreadable:
        log(line)
    result.update({records["model_id"]: model_id}, **write(project, source, folder_work, summary, log, into))
    notes = summary[keys["notes"]]
    return {**result, **({names["result"]["notes"]: notes} if notes else {}), **({names["result"]["unreadable"]: unreadable} if unreadable else {})}


def _pass(project: Project, work: target.Work, model, folder_work: Path, replace: dict | None, decision: str | None, log: Callable[[str], None]) -> tuple:
    names, workspace = layout.names(), project.workspace
    folder = tmdl.write(model, folder_work)
    ask, parts, name = deploying.deploy_ask(
        work, lambda: deploying.deploy_decision(project, DISCOVERY_KIND, workspace, replace), DISCOVERY_KIND, workspace, folder, decision=decision
    )
    item = ask.arguments[layout.tools()["arguments"]["item"]] or runs.Later(ask, "item_id")
    deployed, sources, connections = work.round([ask, *connect.reads(item, workspace, DISCOVERY_KIND)])
    model_id = deploying.recorded_deploy(project, work, deployed, DISCOVERY_KIND, name, workspace, parts)
    found = target.ModelTarget(workspace, model_id, DISCOVERY_KIND)
    made = bind_refresh.bind_and_refresh(project, work, found, connect.plan(sources, connections, project), True, True, DISCOVERY_KIND)
    binding = names["result"]["binding"]
    for bound in made[names["result"]["connections"]]:
        log(instructions.text("discover_connection", path=bound[binding["path"]], connection=bound[binding["connection"]]))
    return model_id, _refresh_key(completed(made[names["result"]["refresh"]]))


def _listed(project: Project, work: target.Work, found: target.ModelTarget, source: dict) -> tuple[list[dict], dict]:
    names, evaluate = layout.names(), config.data(*datafiles.LANGUAGES_DAX)["requests"]["evaluate_table"]
    queries = requests.Queries().folders("discovery")
    asked = {"tables": evaluate.format(table=models.TABLES)}
    if source.get(_source_keys()["freshness_m"]):
        asked["freshness"] = evaluate.format(table=models.FRESHNESS)
    files = {key: queries.named("discovery", names["discovery"][key], query, key) for key, query in asked.items()}
    [answer] = work.round([runs.Ask("queries", found.arguments(), request=queries.request(), own=found.own)])
    members, records = names["members"], names["records"]
    listed = answer.rows(files["tables"])
    freshness = {r[members["freshness_name"]]: r[members["freshness_modified"]] for r in answer.rows(files["freshness"])} if "freshness" in files else {}
    work.apply(answer, lambda: state.record(project, DISCOVERY_KIND, **{records["listed"]: listed, records["freshness"]: freshness}))
    return listed, freshness


def split(source: dict, row: dict) -> tuple[dict, dict]:
    marked = {models.kind_column(c): c for c in {*models.list_columns(source), *row}}
    kinds = {marked[k]: kind for k, kind in row.items() if k in marked and kind is not None}
    return {c: v for c, v in row.items() if c not in marked}, kinds


def _limit(source: dict) -> int | None:
    key = _source_keys()["sample_rows"]
    value = source.get(key) or settings.discovery().get(key)
    return int(value) if value else None


def profiled(
    project: Project, work: target.Work, found: target.ModelTarget, source: dict, listed: list[dict], freshness: dict, log: Callable[[str], None]
) -> tuple[list, dict]:
    keys = layout.names()["profile_record"]
    if not listed:
        return [], {keys["notes"]: [], keys["tables"]: [], keys["joins"]: [], keys["unreadable"]: []}
    names = layout.names()["discovery"]
    evaluate = config.data(*datafiles.LANGUAGES_DAX)["requests"]["evaluate_table"]
    queries = requests.Queries().folders("discovery", "joins")
    asked = {"schema": evaluate.format(table=models.SCHEMA), "rows": evaluate.format(table=models.ROWS), "failures": profile.failures_query(models.VALUES)}
    asked["stats"] = profile.stats_query()
    asked["presence"], asked["samples"] = profile.presence_query(), profile.sample_query()
    asked["times"], asked["pairs"] = evaluate.format(table=models.TIMES), evaluate.format(table=models.PAIRS)
    files = {key: queries.named("discovery", names[key], query, key) for key, query in asked.items()}
    [answer] = work.round([runs.Ask("queries", found.arguments(), request=queries.request(), own=found.own)])
    failures = answer.rows(files["failures"])
    schema, rows = _readable(answer.rows(files["schema"]), failures), _readable(answer.rows(files["rows"]), failures)
    stats = answer.rows(files["stats"])
    notes = []
    presence, samples = _optional(answer, files, ("presence", "samples"), notes, "type_hints")
    timed = _optional(answer, files, ("times", "pairs"), notes, "time_profile")
    times, pairs = (None if got is None else _readable(got, failures) for got in timed)
    columns = models.COLUMNS
    failed: dict[int, list[dict]] = {}
    for r in failures:
        failed.setdefault(int(r[columns["item"]]), []).append({keys["contribution"]: r[columns["failed"]], keys["message"]: r.get(columns["message"])})
    for found in failed.values():
        found.sort(key=lambda f: models.CONTRIBUTIONS.index(f[keys["contribution"]]))
    values = {p: split(source, row) for p, row in enumerate(listed)}
    items = {p: given for p, (given, _) in values.items() if p not in failed}
    unreadable = [
        {keys["name"]: values[p][0].get(columns["name"]), keys["source"]: values[p][0], keys["source_kinds"]: values[p][1], keys["failed"]: failed[p]}
        for p in sorted(failed)
    ]
    summarize = partial(profile.summarize, limit=_limit(source))
    first = summarize(items, schema, rows, stats, freshness, presence, samples, times, pairs, None)
    candidates = joins.candidates(first)
    more = requests.Queries()
    recency_file = more.named("discovery", names["recency"], profile.recency_query(), "recency") if times is not None and freshness else None
    join_files = [more.add("joins", q, "joins")[0] for q in joins.queries(candidates)]
    latest, found_joins = None, []
    if more.entries:
        [later] = work.round([runs.Ask("queries", found.arguments(), request=more.request(), own=found.own)])
        if recency_file is not None:
            error = later.query_error(recency_file)
            if error is None:
                latest = later.rows(recency_file)
            else:
                notes.append(instructions.text("discover_unavailable", what=instructions.text("discover_recency"), error=_short(error)))
        errors = [later.query_error(f) for f in join_files]
        if any(e is not None for e in errors):
            notes.append(instructions.text("discover_unavailable", what=instructions.text("discover_joins"), error=_short(next(e for e in errors if e))))
        else:
            found_joins = joins.confirmed(candidates, [r for f in join_files for r in later.rows(f)])
    profiles = summarize(items, schema, rows, stats, freshness, presence, samples, times, pairs, latest) if latest is not None else first
    for entry in profiles:
        entry[keys["source_kinds"]] = values[entry[keys["position"]]][1]
    log(_texts()["profiled"].format(count=len(profiles)))
    return profiles, {keys["notes"]: notes, keys["tables"]: profiles, keys["joins"]: found_joins, keys["unreadable"]: unreadable}


def _readable(found: list[dict], failures: list[dict]) -> list[dict]:
    failed = models.COLUMNS["failed"]
    kept = [r for r in found if r.get(failed) is None]
    failures.extend(r for r in found if r.get(failed) is not None)
    return kept


def _optional(answer, files: dict, keys: tuple[str, str], notes: list, what: str) -> tuple:
    errors = [answer.query_error(files[k]) for k in keys]
    if any(e is not None for e in errors):
        notes.append(instructions.text("discover_unavailable", what=instructions.text(f"discover_{what}"), error=_short(next(e for e in errors if e))))
        return None, None
    return tuple(answer.rows(files[k]) for k in keys)


def _profile(project: Project, workspace: str, listing, profiling: Callable, folder_work: Path) -> str:
    choices, records = layout.names()["decision"]["profile_choices"], layout.names()["records"]
    if _reusable(project):
        return choices["reuse"]
    if not _refreshed(project, workspace):
        return choices["fresh"]
    known = state.item(project, DISCOVERY_KIND)
    held = known.get(records["definition_sha256"])
    if held == _digest(listing, folder_work):
        return choices["resume_list"]
    listed = known.get(records["listed"])
    return choices["resume_profile"] if listed and held == _digest(profiling(listed), folder_work) else choices["fresh"]


def _digest(model, folder_work: Path) -> str:
    return pbip.digest(pbip.parts(tmdl.write(model, folder_work)))


def write(project: Project, source: dict, work: Path, summary: dict, log: Callable[[str], None], into: Path | None = None) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    markdown, profiled = render.markdown(project.name, summary), render.to_json(summary)
    written = _drafted(project, summary, source, work, log, into)
    project.path(PROFILE_FILE).write_text(markdown)
    (work / _profile_json()).write_text(profiled)
    return written


def _same_source(source: dict, profiled: dict) -> bool:
    names = layout.names()
    record, compared, params = names["connection_record"], names["profile_source"]["compared"], _source_keys()["params"]
    held, keys = (profiled[record["source"]], compared["source"]) if record["source"] in profiled else (profiled, compared["template"])

    def plain(given: dict, key: str):
        value = given.get(key)
        return {k: str(v) for k, v in (value or {}).items()} if key == params else value or None

    return isinstance(held, dict) and all(plain(source, key) == plain(held, key) for key in keys)


def _merged(project: Project, log: Callable[[str], None]) -> dict:
    resolved = resolve_sources(project)
    names, found, missing = layout.names(), {}, []
    for name, given in project.sources.items():
        candidate = next(_candidates(project, given), None)
        if candidate is None:
            missing.append(name)
            continue
        connection_id, home, profile_info, saved = candidate
        log(_reused(connection_id, home, profile_info))
        found[name] = (connection_id, json.loads(saved.read_text()))
    if missing:
        raise ProjectError(
            _texts()["sources_unprofiled"].format(names=config.listed(missing), workspace=project.workspace or _texts()["workspace_placeholder"])
        )
    summaries = {name: summary for name, (_, summary) in found.items()}
    work = project.work / DISCOVERY_DIR
    work.mkdir(parents=True, exist_ok=True)
    texts = _texts()
    project.path(PROFILE_FILE).write_text(
        "\n".join(render.markdown(texts["source_title"].format(title=project.name, source=name), summary) for name, summary in summaries.items())
    )
    (work / _profile_json()).write_text(render.to_json({names["profile_record"]["sources"]: summaries}))
    first = project.first_source
    written = _drafted(project, draft.merged(summaries, first), resolved[first], work, log)
    return {names["result"]["reused"]: {name: connection_id for name, (connection_id, _) in found.items()}, **written}


def _drafted(project: Project, summary: dict, source: dict, work: Path, log: Callable[[str], None], into: Path | None = None) -> dict:
    names, texts = layout.names(), _texts()
    drafted = into or (project.path(MODEL_FILE) if not project.path(MODEL_FILE).exists() else work / names["work_files"]["model_draft"])
    drafted.write_text(
        draft.model_yaml(
            naming.item("semantic_model", project.dir, project.name, project.requirement),
            summary,
            source,
            settings.rules(project.dir, project.requirement, project.report_template),
        )
    )
    log(texts["drafted"].format(path=drafted, holds=config.listed(texts["draft_holds"]), steps=config.listed(texts["draft_steps"])))
    log(guide.leaf("model", project, rules=True))
    shown, profiled = names["result"], names["profile_record"]
    return {
        shown["tables"]: len(summary.get(profiled["tables"]) or []),
        shown["joins"]: len(summary.get(profiled["joins"]) or []),
        shown["profile"]: str(project.path(PROFILE_FILE)),
        "draft": str(drafted),
    }


def _candidates(project: Project, source: dict | None = None):
    source = project.source if source is None else source
    if not project.data_sources:
        return
    try:
        root = catalog_roots.catalog_root()
        mapping = catalog_mapping.mapping(root)
        tenant = catalog_roots.tenant()
    except SpotUltraError:
        return
    for ds in project.data_sources:
        for connection_id in catalog_mapping.usable_connections(root, ds, tenant, mapping):
            home = connection.home(root, connection_id)
            saved, profile_info = home / WORK_DIR / DISCOVERY_DIR / _profile_json(), connection.profile(root, connection_id)
            if not saved.is_file() or not profile_info:
                continue
            if not _same_source(source, profile_info):
                continue
            yield connection_id, home, profile_info, saved


def _reused(connection_id: str, home: Path, profile_info: dict) -> str:
    progress, state = layout.texts()["progress"], kit_result.recorded(profile_info)
    profiled = profile_info.get(layout.names()["connection_record"]["profiled_utc"])
    shown = progress["profile_partial"].format(status=state) if state else ""
    return progress["profile_reused"].format(connection=connection_id, path=home / PROFILE_FILE, profiled=profiled, state=shown)


def _reusable(project: Project) -> bool:
    return next(_candidates(project), None) is not None


def _reuse(project: Project, source: dict, work: Path, log: Callable[[str], None], into: Path | None = None) -> dict | None:
    for connection_id, home, profile_info, saved in _candidates(project):
        summary = json.loads(saved.read_text())
        names = layout.names()
        model_id = names["records"]["model_id"]
        log(_reused(connection_id, home, profile_info))
        return {names["result"]["reused"]: connection_id, model_id: profile_info.get(model_id), **write(project, source, work, summary, log, into)}
    return None


def _refreshed(project: Project, workspace: str) -> bool:
    records = layout.names()["records"]
    known = state.item(project, DISCOVERY_KIND)
    key = _known_refresh(known)
    held = known.get(records["workspace_id"]) == workspace and known.get(records["item_id"])
    return bool(held) and key is not None and known.get(records["profiled_refresh_id"]) != key


def _known_refresh(known: dict):
    records = layout.names()["records"]
    refresh_id = known.get(records["refresh_id"])
    return refresh_id if refresh_id is not None else known.get(records["refresh_request_id"])


def _refresh_key(refreshed: dict):
    refresh_id = target.member("refresh_id")
    return refreshed.get(refresh_id) if refreshed.get(refresh_id) is not None else refreshed.get(target.member("refresh_request"))


def _failures(unreadable: dict, keys: dict) -> str:
    shown = (instructions.text("discover_failed", contribution=f[keys["contribution"]], error=_short(f[keys["message"]])) for f in unreadable[keys["failed"]])
    return config.listed(shown)


def _short(error: Exception) -> str:
    space = config.data(*datafiles.MESSAGES_DEVELOP)["evidence"]["space"]
    return space.join(str(error).split())[: int(layout.names()["limits"]["error_chars"])]


def completed(result: dict) -> dict:
    if result.get(target.member("refresh_status")) == target.member("refresh_completed"):
        return result
    error = str(result.get(target.member("refresh_error")) or "")
    if instructions.text("refresh_dynamic_marker") in error:
        error += instructions.text("refresh_dynamic")
    raise ServiceError(instructions.text("refresh_failed", status=result.get(target.member("refresh_status")), error=error))


def register(command) -> None:
    command("discover", exchange=True).replace()


def invoke(args):
    project = opening.open_project(args.project)
    return run(project, target.Work(command_run.project_run(project, args)), output.progress, args.replace)
