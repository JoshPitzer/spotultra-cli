import json
from collections.abc import Callable
from contextlib import ExitStack
from functools import partial
from pathlib import Path

from ... import config, datafiles, textfiles
from ...core import connection, library, pbip, settings
from ...core.catalog import mapping as catalog_mapping
from ...core.catalog import roots as catalog_roots
from ...core.catalog.layout import DISCOVERY_KIND
from ...core.discovery import documented, draft, joins, models, profile, render
from ...core.kit import names as kit_names
from ...core.kit import result as kit_result
from ...core.model import tmdl
from ...core.profiling import entries
from ...core.project import DISCOVERY_DIR, PROFILE_FILE, WORK_DIR, Project, resolve_source, resolve_sources
from ...errors import ProjectError, SpotUltraError
from ...exchange import instructions, layout, requests, runs
from ..shared import catalog_context, connect, state, target
from ..shared.publish import bind_refresh, deploying, navigation, refreshing
from ..shared.session import command_run, inputs, opening, output
from . import publication


def _source_keys() -> dict:
    return config.data(*datafiles.PROJECT_SPEC_KEYS)["spotultra.yaml"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_SOURCES)["discover"]


def _profile_json() -> str:
    return layout.names()["work_files"]["profile_json"]


def run(
    project: Project,
    work: target.Work,
    log: Callable[[str], None] = print,
    replace: dict | None = None,
    into: Path | None = None,
    *,
    transaction: ExitStack | None = None,
    relationships=(),
) -> dict:
    target.refuse_model_commands(project, "discover")
    if len(project.sources) > 1:
        if relationships:
            raise ProjectError(instructions.text("relationship_multi"))
        return _merged(project, log)
    source = resolve_source(project, templates=library.sources())
    root = catalog_context.root(project)
    folder_work = project.work / DISCOVERY_DIR
    workspace = project.workspace
    name = catalog_context.item(DISCOVERY_KIND, root, project.name, project.requirement)
    sample_rows = _limit(source, root)
    for field in (_source_keys()["sample_m"], _source_keys()["preview_page_m"]):
        if field in source and not (isinstance(source[field], str) and source[field].strip()):
            raise ProjectError(_texts()["preview_expression"].format(field=field))
    native_sample = source.get(_source_keys()["sample_m"])
    preview = native_sample or source.get(_source_keys()["preview_page_m"])
    read_source = {**source, library.spec_keys()["source"]["table_m"]: preview} if preview else source
    navigate = navigation.from_resolved(project, {project.first_source: read_source})["navigate"]
    listing = models.listing(name, source)

    def profiling(listed: list[dict], parent_keys: tuple = ()):
        reads = [navigate(*split(source, row)) for row in listed]
        if preview:
            call = library.spec_keys()["discovery"]["m"]["sample_call" if native_sample else "preview_pages"]
            reads = [call.format(function=expression, rows=sample_rows) for expression in reads]
        return models.profiling(name, source, sample_rows, listed, reads, parent_keys)

    names = layout.names()
    records, choices = names["records"], names["decision"]["profile_choices"]
    decided = work.decide(names["decisions"]["profile"], lambda: _profile(project, workspace, listing, profiling, folder_work, reuse=not relationships))
    if decided == choices["reuse"]:
        reused = _reuse(project, source, folder_work, log, into, transaction)
        if reused:
            return reused
    _review_read(source, root, work, project, sample_rows, bool(preview))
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

    def prepare_parent_keys(parent_keys):
        nonlocal refresh_key
        _, refresh_key = _pass(project, work, profiling(listed, parent_keys), folder_work, None, names["decisions"]["parent_keys_deploy"], log)

    profiles, summary = profiled(project, work, found, source, listed, freshness, log, prepare_parent_keys, relationships)
    summary[records["model_id"]] = model_id
    recency = profile.recency(profiles)
    if recency:
        summary[names["profile_record"]["recency"]] = recency
    keys = names["profile_record"]
    unreadable = [instructions.text("discover_unreadable", name=u[keys["name"]], error=_failures(u, keys)) for u in summary[keys["unreadable"]]]
    for line in unreadable:
        log(line)
    with ExitStack() as local:
        published = publication.write(project, source, folder_work, summary, log, into, transaction=transaction or local, **publication.draft_inputs(project))
        result.update({records["model_id"]: model_id}, **published)
        (transaction or local).enter_context(publication.restore_on_error(state.record_path(project)))
        state.mark_profiled(project, DISCOVERY_KIND, refresh_key)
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
    return model_id, _refresh_key(refreshing.completed(made[names["result"]["refresh"]]))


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


def _review_read(source: dict, root: Path, work: target.Work, project: Project, rows: int, preview: bool) -> None:
    field = _source_keys()["full_export_bytes"]
    if field not in source and not preview:
        return
    budget = settings.discovery(root)["profiling"]["budget"]
    maximum = min(budget["max_scan_bytes_per_source"], budget["max_scan_bytes_total"])
    if field in source:
        cost = source[field]
        if type(cost) is not int or cost < 0:
            raise ProjectError(_texts()["export_unsized"].format(rows=rows, maximum=maximum))
        if cost > maximum:
            raise ProjectError(_texts()["export_over_budget"].format(cost=cost, maximum=maximum, rows=rows))
        notice = _texts()["export_review"].format(cost=cost, maximum=maximum, rows=rows, name=project.name)
    else:
        if maximum <= 0:
            raise ProjectError(_texts()["preview_no_budget"])
        notice = _texts()["preview_review"].format(rows=rows, name=project.name)
    scope = requests.digest({"source": source, "notice": notice, "workspace": project.workspace}, None)
    if not work.run.reviewed(layout.names()["decisions"]["read_review"], scope):
        raise instructions.review_read(work.run.subject, project.workspace, work.run.given, notice)


def _limit(source: dict, root: Path) -> int:
    key = _source_keys()["sample_rows"]
    return settings.sample_rows(source if key in source else settings.discovery(root))


def profiled(
    project: Project,
    work: target.Work,
    found: target.ModelTarget,
    source: dict,
    listed: list[dict],
    freshness: dict,
    log: Callable[[str], None],
    prepare_parent_keys: Callable,
    relationships=(),
) -> tuple[list, dict]:
    keys = layout.names()["profile_record"]
    if not listed:
        summary = {keys["notes"]: [], keys["tables"]: [], keys["joins"]: [], keys["unreadable"]: []}
        return [], documented.publish(summary, documented.resolve([], relationships))
    names = layout.names()["discovery"]
    evaluate = config.data(*datafiles.LANGUAGES_DAX)["requests"]["evaluate_table"]
    queries = requests.Queries().folders("discovery", "joins")
    asked = {"schema": evaluate.format(table=models.SCHEMA), "rows": evaluate.format(table=models.ROWS), "failures": profile.failures_query(models.VALUES)}
    listed_values = settings.listed_values(catalog_context.root(project))
    asked["stats"] = profile.stats_query(listed_values)
    asked["presence"] = profile.presence_query()
    if listed_values:
        asked["samples"] = profile.sample_query(listed_values)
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
    values, items, unreadable = _normalized_failures(source, listed, failures)
    native_sample = bool(source.get(_source_keys()["sample_m"]))
    preview = native_sample or bool(source.get(_source_keys()["preview_page_m"]))
    limit = _limit(source, catalog_context.root(project))
    summarize = partial(profile.summarize, limit=limit, preview=preview)
    first = summarize(items, schema, rows, stats, freshness, presence, samples, times, pairs, None)
    checks, candidates, explicit, parents = _evidence_plan(first, relationships, preview, native_sample, limit, notes)
    if parents:
        prepare_parent_keys(parents)
    more = requests.Queries()
    recency_file = more.named("discovery", names["recency"], profile.recency_query(), "recency") if times is not None and freshness else None
    join_files = [more.add("joins", q, "joins")[0] for q in joins.queries(candidates)]
    mapped_files = {
        (t["name"], c["name"], kt["name"], kc["name"]): more.add("joins", joins.queries([(t, c, kt, kc, score)], parent_evidence=True)[0], "joins")[0]
        for t, c, kt, kc, score in explicit
    }
    latest, found_joins = None, []
    if more.entries:
        [later] = work.round([runs.Ask("queries", found.arguments(), request=more.request(), own=found.own)])
        if recency_file is not None:
            error = later.query_error(recency_file)
            if error is None:
                latest = later.rows(recency_file)
            else:
                notes.append(instructions.text("discover_unavailable", what=instructions.text("discover_recency"), error=_one_line(error)))
        for check in checks:
            if check.pair:
                t, c, kt, kc, _ = check.pair
                file = mapped_files[t["name"], c["name"], kt["name"], kc["name"]]
                error = later.query_error(file)
                documented.query_result(check, [] if error is not None else later.rows(file), error)
        errors = [later.query_error(f) for f in join_files]
        if any(e is not None for e in errors):
            notes.append(instructions.text("discover_unavailable", what=instructions.text("discover_joins"), error=_one_line(next(e for e in errors if e))))
        else:
            found_joins = joins.confirmed(candidates, [r for f in join_files for r in later.rows(f)], notes)
    profiles = summarize(items, schema, rows, stats, freshness, presence, samples, times, pairs, latest) if latest is not None else first
    for entry in profiles:
        entry[keys["source_kinds"]] = values[entry[keys["position"]]][1]
    log(_texts()["profiled"].format(count=len(profiles)))
    summary = {keys["notes"]: notes, keys["tables"]: profiles, keys["joins"]: found_joins, keys["unreadable"]: unreadable}
    return profiles, documented.publish(summary, checks)


def _normalized_failures(source: dict, listed: list[dict], failures: list[dict]) -> tuple[dict, dict, list]:
    keys = layout.names()["profile_record"]
    columns = models.COLUMNS
    failed: dict[int, list[dict]] = {}
    for r in failures:
        failed.setdefault(int(r[columns["item"]]), []).append({keys["contribution"]: r[columns["failed"]], keys["message"]: r.get(columns["message"])})
    for group in failed.values():
        group.sort(key=lambda f: models.CONTRIBUTIONS.index(f[keys["contribution"]]))
    values = {p: split(source, row) for p, row in enumerate(listed)}
    items = {p: given for p, (given, _) in values.items() if p not in failed}
    unreadable = [
        {keys["name"]: values[p][0].get(columns["name"]), keys["source"]: values[p][0], keys["source_kinds"]: values[p][1], keys["failed"]: failed[p]}
        for p in sorted(failed)
    ]
    return values, items, unreadable


def _evidence_plan(first: list, relationships, preview: bool, native_sample: bool, limit: int, notes: list) -> tuple:
    keys = layout.names()["profile_record"]
    checks = documented.query_checks(first, relationships)
    if preview:
        for check in checks:
            if check.pair:
                check.pair, check.detail = None, _texts()["preview_parent"]
        label = _texts()["native_sample_result" if native_sample else "preview_result"]
        notes.extend(label.format(table=t[keys["name"]], rows=t[keys["rows"]], limit=limit) for t in first)
    candidates = documented.unspecified(joins.candidates(first, probe_sampled=not preview), relationships)
    explicit = documented.unique_pairs(checks)
    parents = tuple(dict.fromkeys((kt[keys["position"]], kc[keys["name"]]) for _, _, kt, kc, _ in [*candidates, *explicit] if keys["sampled"] in kt))
    return checks, candidates, explicit, parents


def _readable(found: list[dict], failures: list[dict]) -> list[dict]:
    failed = models.COLUMNS["failed"]
    kept = [r for r in found if r.get(failed) is None]
    failures.extend(r for r in found if r.get(failed) is not None)
    return kept


def _optional(answer, files: dict, keys: tuple[str, str], notes: list, what: str) -> tuple:
    errors = [answer.query_error(files[k]) for k in keys if k in files]
    if any(e is not None for e in errors):
        notes.append(instructions.text("discover_unavailable", what=instructions.text(f"discover_{what}"), error=_one_line(next(e for e in errors if e))))
        return None, None
    return tuple(answer.rows(files[k]) if k in files else None for k in keys)


def _profile(project: Project, workspace: str, listing, profiling: Callable, folder_work: Path, *, reuse: bool = True) -> str:
    choices, records = layout.names()["decision"]["profile_choices"], layout.names()["records"]
    if reuse and _reusable(project):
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


def _same_source(source: dict, profiled: dict) -> bool:
    names = layout.names()
    record, compared, params = names["connection_record"], names["profile_source"]["compared"], _source_keys()["params"]
    held, keys = (profiled[record["source"]], compared["source"]) if record["source"] in profiled else (profiled, compared["template"])

    def plain(given: dict, key: str):
        value = given.get(key)
        return {k: str(v) for k, v in (value or {}).items()} if key == params else value or None

    return isinstance(held, dict) and all(plain(source, key) == plain(held, key) for key in keys)


def _merged(project: Project, log: Callable[[str], None]) -> dict:
    resolved = resolve_sources(project, templates=library.sources())
    names, found, missing = layout.names(), {}, []
    for name, given in project.sources.items():
        candidate = next(_candidates(project, given), None)
        if candidate is None:
            missing.append(name)
            continue
        connection_id, home, profile_info, saved = candidate
        log(_reused(connection_id, home, profile_info))
        found[name] = (connection_id, _read_profile(saved))
    if missing:
        raise ProjectError(
            _texts()["sources_unprofiled"].format(names=config.listed(missing), workspace=project.workspace or _texts()["workspace_placeholder"])
        )
    summaries = {name: summary for name, (_, summary) in found.items()}
    work = project.work / DISCOVERY_DIR
    texts = _texts()
    inputs = publication.draft_inputs(project)
    markdown = "\n".join(
        render.markdown(texts["source_title"].format(title=project.name, source=name), summary, inputs["listed_values"]) for name, summary in summaries.items()
    )
    profiled = render.to_json({names["profile_record"]["sources"]: summaries})
    first = project.first_source
    written = publication.write(project, resolved[first], work, draft.merged(summaries, first), log, rendered=(markdown, profiled), **inputs)
    return {names["result"]["reused"]: {name: connection_id for name, (connection_id, _) in found.items()}, **written}


def _usable_inventory(root: Path, connection_id: str, info: dict) -> bool:
    keys = layout.names()["connection_record"]
    if keys["status"] not in info or info.get(keys["model_id"]):
        return True
    identity = kit_names.kit_settings()["inventory_provenance"]
    if identity["field"] in info:
        return info[identity["field"]] in (identity["current"], identity["opaque"])
    kind, _ = connection.stored_details(root, connection_id)
    entry = entries.entry(root, kind) if kind else None
    return bool(entry and entries.route_of(entry[1]) == layout.names()["profiling_manifest"]["files"])


def _candidates(project: Project, source: dict | None = None):
    source = project.source if source is None else source
    if not project.data_sources:
        return
    try:
        root = catalog_context.root(project)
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
            if not _same_source(source, profile_info) or not _usable_inventory(root, connection_id, profile_info):
                continue
            yield connection_id, home, profile_info, saved


def _reused(connection_id: str, home: Path, profile_info: dict) -> str:
    progress, state = layout.texts()["progress"], kit_result.recorded(profile_info)
    profiled = profile_info.get(layout.names()["connection_record"]["profiled_utc"])
    shown = progress["profile_partial"].format(status=state) if state else ""
    return progress["profile_reused"].format(connection=connection_id, path=home / PROFILE_FILE, profiled=profiled, state=shown)


def _read_profile(path: Path) -> dict:
    summary = json.loads(textfiles.read(path))
    record = layout.names()["profile_record"]
    if recency := summary.get(record["recency"]):
        summary[record["recency"]] = {record["tables"]: recency[record["tables"]]}
    return summary


def _reusable(project: Project) -> bool:
    return next(_candidates(project), None) is not None


def _reuse(project: Project, source: dict, work: Path, log: Callable[[str], None], into: Path | None, transaction: ExitStack | None) -> dict | None:
    for connection_id, home, profile_info, saved in _candidates(project):
        summary = _read_profile(saved)
        names = layout.names()
        model_id = names["records"]["model_id"]
        log(_reused(connection_id, home, profile_info))
        return {
            names["result"]["reused"]: connection_id,
            model_id: profile_info.get(model_id),
            **publication.write(project, source, work, summary, log, into, transaction=transaction, **publication.draft_inputs(project)),
        }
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
    shown = (
        instructions.text("discover_failed", contribution=f[keys["contribution"]], error=_one_line(f[keys["message"]])) for f in unreadable[keys["failed"]]
    )
    return config.listed(shown)


def _one_line(error: str) -> str:
    space = config.data(*datafiles.MESSAGES_DEVELOP)["evidence"]["space"]
    return space.join(str(error).split())


def register(command) -> None:
    c = command("discover", exchange=True)
    c.replace()
    inputs.relationship_option(c)


def invoke(args):
    project = opening.open_project(args.project)
    return run(
        project, target.Work(command_run.project_run(project, args)), output.progress, args.replace, relationships=inputs.relationships(args.relationship)
    )
