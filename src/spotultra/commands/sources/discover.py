import json
from collections.abc import Callable
from pathlib import Path

from ... import config
from ...core import connection, naming, pbip, raw, settings
from ...core.catalog import mapping as catalog_mapping
from ...core.catalog import roots as catalog_roots
from ...core.catalog.layout import NAMING_KINDS
from ...core.discovery import draft, joins, models, profile, render
from ...core.model import tmdl
from ...core.project import DISCOVERY_DIR, MODEL_FILE, PROFILE_FILE, WORK_DIR, Project, resolve_source
from ...errors import ProjectError, ServiceError, SpotUltraError
from ...exchange import instructions, layout, requests, runs
from ..develop import guide
from ..shared import connect, publish, session, state, target

PROFILE_JSON = "profile.json"
DISCOVERY_KIND = NAMING_KINDS[2]


def _source_keys() -> dict:
    return config.data("project", "spec-keys.yaml")["spotultra.yaml"]


def run(project: Project, work: target.Work, log: Callable[[str], None] = print, replace: dict | None = None) -> dict:
    target.refuse_model_commands(project, "discover")
    source = resolve_source(project)
    folder_work = project.work / DISCOVERY_DIR
    workspace = project.workspace
    model = models.model(naming.item(DISCOVERY_KIND, project.dir, project.name, project.requirement), source, source.get(_source_keys()["sample_rows"]))
    names = layout.names()
    records, choices = names["records"], names["decision"]["profile_choices"]
    decided = work.decide(names["decisions"]["profile"], lambda: _profile(project, source, workspace, model, folder_work))
    if decided == choices["reuse"]:
        reused = _reuse(project, source, folder_work, log)
        if reused:
            return reused
    folder = tmdl.write(model, folder_work)
    result = {}
    if decided == choices["resume"]:
        known = state.item(project, DISCOVERY_KIND)
        model_id = str(known[records["item_id"]])
        refresh_key = _known_refresh(known)
        result["resumed"] = f"resumed from refresh {refresh_key}"
        log(result["resumed"])
    else:
        ask, parts, name = publish.deploy_ask(
            work, lambda: publish.deploy_decision(project, DISCOVERY_KIND, workspace, replace), DISCOVERY_KIND, workspace, folder
        )
        item = ask.arguments["item"] or runs.Later(ask, "item_id")
        deployed, sources, connections = work.round([ask, *connect.reads(item, workspace, DISCOVERY_KIND)])
        model_id = publish.recorded_deploy(project, work, deployed, DISCOVERY_KIND, name, workspace, parts)
        found = target.ModelTarget(workspace, model_id, DISCOVERY_KIND)
        made = publish.bind_and_refresh(project, work, found, connect.plan(sources, connections, connect.named(project)), True, True, DISCOVERY_KIND)
        for bound in made[names["result"]["connections"]]:
            log(f"connection: {bound['path']} -> {bound['connection']}")
        refresh_key = _refresh_key(completed(made[names["result"]["refresh"]]))
    found = target.ModelTarget(workspace, model_id, DISCOVERY_KIND)
    profiles, summary = profiled(project, work, found, source, log)
    summary[records["model_id"]] = model_id
    recency = profile.recency(profiles, int(settings.rules(project.dir, project.requirement, project.report_template)["recency"]["gap_days"]))
    if recency:
        summary[names["profile_record"]["recency"]] = recency
    state.record(project, DISCOVERY_KIND, **{records["profiled_refresh_id"]: refresh_key})
    result.update({records["model_id"]: model_id}, **_write(project, source, folder_work, summary, log))
    notes = summary[names["profile_record"]["notes"]]
    return {**result, **({names["result"]["notes"]: notes} if notes else {})}


def profiled(project: Project, work: target.Work, found: target.ModelTarget, source: dict, log: Callable[[str], None]) -> tuple[list, dict]:
    names = layout.names()["discovery"]
    evaluate = layout.names()["dax"]["evaluate_table"]
    queries = requests.Queries().folders("discovery", "joins")
    asked = {"tables": evaluate.format(table=models.TABLES), "schema": evaluate.format(table=models.SCHEMA), "rows": evaluate.format(table=models.ROWS)}
    asked["stats"] = profile.stats_query()
    asked["presence"], asked["samples"] = profile.presence_query(), profile.sample_query()
    asked["times"], asked["pairs"] = evaluate.format(table=models.TIMES), evaluate.format(table=models.PAIRS)
    if source.get(_source_keys()["freshness_m"]):
        asked["freshness"] = evaluate.format(table=models.FRESHNESS)
    files = {key: queries.named("discovery", names[key], query, key) for key, query in asked.items()}
    [answer] = work.round([runs.Ask("queries", found.arguments(), request=queries.request(), own=found.own)])
    listed = answer.rows(files["tables"])
    if not listed:
        raise ServiceError("the source listed no tables; check the source params")
    _unique(listed, source.get("list_columns") or [])
    members = layout.names()["members"]
    freshness = {r[members["freshness_name"]]: r[members["freshness_modified"]] for r in answer.rows(files["freshness"])} if "freshness" in files else {}
    schema, rows, stats = answer.rows(files["schema"]), answer.rows(files["rows"]), answer.rows(files["stats"])
    notes = []
    presence, samples = _optional(answer, files, ("presence", "samples"), notes, "type_hints")
    times, pairs = _optional(answer, files, ("times", "pairs"), notes, "time_profile")
    first = profile.summarize(listed, schema, rows, stats, freshness, presence, samples, times, pairs, None)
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
    profiles = profile.summarize(listed, schema, rows, stats, freshness, presence, samples, times, pairs, latest) if latest is not None else first
    log(f"profiled {len(profiles)} tables")
    keys = layout.names()["profile_record"]
    return profiles, {keys["notes"]: notes, keys["tables"]: profiles, keys["joins"]: found_joins}


def _optional(answer, files: dict, keys: tuple[str, str], notes: list, what: str) -> tuple:
    errors = [answer.query_error(files[k]) for k in keys]
    if any(e is not None for e in errors):
        notes.append(instructions.text("discover_unavailable", what=instructions.text(f"discover_{what}"), error=_short(next(e for e in errors if e))))
        return None, None
    return tuple(answer.rows(files[k]) for k in keys)


def _profile(project: Project, source: dict, workspace: str, model, folder_work: Path) -> str:
    choices = layout.names()["decision"]["profile_choices"]
    if _reusable(project):
        return choices["reuse"]
    return choices["resume"] if _resumable(project, workspace, tmdl.write(model, folder_work)) else choices["fresh"]


def _write(project: Project, source: dict, work: Path, summary: dict, log: Callable[[str], None]) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    project.path(PROFILE_FILE).write_text(render.markdown(project.name, summary))
    (work / PROFILE_JSON).write_text(render.to_json(summary))
    drafted = project.path(MODEL_FILE) if not project.path(MODEL_FILE).exists() else work / "model.draft.yaml"
    drafted.write_text(
        draft.model_yaml(
            naming.item("semantic_model", project.dir, project.name, project.requirement),
            summary,
            source,
            settings.rules(project.dir, project.requirement, project.report_template),
        )
    )
    log(f"model draft: {drafted} (typed columns, relationships, Date and freshness tables; rename, drop, label, then add measures)")
    log(guide.leaf("model", project))
    return {
        "tables": len(summary.get("tables") or []),
        "joins": len(summary.get("joins") or []),
        "profile": str(project.path(PROFILE_FILE)),
        "draft": str(drafted),
    }


def _same_source(source: dict, profiled: dict) -> bool:
    names = layout.names()
    record, compared, params = names["connection_record"], names["profile_source"]["compared"], names["project_config"]["params"]
    held, keys = (profiled[record["source"]], compared["source"]) if record["source"] in profiled else (profiled, compared["template"])

    def plain(given: dict, key: str):
        value = given.get(key)
        return {k: str(v) for k, v in (value or {}).items()} if key == params else value

    return isinstance(held, dict) and all(plain(source, key) == plain(held, key) for key in keys)


def _candidates(project: Project):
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
            record_file, saved = home / connection.RECORD_FILE, home / WORK_DIR / DISCOVERY_DIR / PROFILE_JSON
            if not record_file.is_file() or not saved.is_file():
                continue
            profile_info = raw.read_json(record_file).get("profile") or {}
            if not _same_source(project.source, profile_info):
                continue
            yield connection_id, home, profile_info, saved


def _reusable(project: Project) -> bool:
    return next(_candidates(project), None) is not None


def _reuse(project: Project, source: dict, work: Path, log: Callable[[str], None]) -> dict | None:
    for connection_id, home, profile_info, saved in _candidates(project):
        summary = json.loads(saved.read_text())
        names = layout.names()
        model_id = names["records"]["model_id"]
        profiled_utc = profile_info.get(names["connection_record"]["profiled_utc"])
        log(layout.texts()["progress"]["profile_reused"].format(connection=connection_id, path=home / PROFILE_FILE, profiled=profiled_utc))
        return {names["result"]["reused"]: connection_id, model_id: profile_info.get(model_id), **_write(project, source, work, summary, log)}
    return None


def _resumable(project: Project, workspace: str, folder: Path) -> bool:
    records = layout.names()["records"]
    known = state.item(project, DISCOVERY_KIND)
    key = known.get("refresh_id") if known.get("refresh_id") is not None else known.get("refresh_request_id")
    if key is None or known.get(records["profiled_refresh_id"]) == key or known.get(records["workspace_id"]) != workspace or not known.get(records["item_id"]):
        return False
    return known.get(records["definition_sha256"]) == pbip.digest(pbip.parts(Path(folder)))


def _known_refresh(known: dict):
    records = layout.names()["records"]
    refresh_id = known.get(records["refresh_id"])
    return refresh_id if refresh_id is not None else known.get(records["refresh_request_id"])


def _refresh_key(refreshed: dict):
    return refreshed.get("id") if refreshed.get("id") is not None else refreshed.get("requestId")


def _unique(listed: list[dict], columns: list[str]) -> None:
    seen: dict[str, list[dict]] = {}
    for row in listed:
        seen.setdefault(str(row["Name"]).casefold(), []).append(row)
    duplicates = {rows[0]["Name"]: rows for rows in seen.values() if len(rows) > 1}
    if duplicates:
        shown = "; ".join(f"'{name}': " + ", ".join(str({k: r.get(k) for k in columns if k != "Name"} or r) for r in rows) for name, rows in duplicates.items())
        raise ProjectError(
            f"the source lists several tables with the same Name ({shown}); "
            "Power BI compares text case-insensitively, so the template's list_m must give each table a unique Name"
        )


def _short(error: Exception) -> str:
    return " ".join(str(error).split())[:300]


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
    project = session.open_project(args.project)
    return run(project, target.Work(session.project_run(project, args)), session.progress, args.replace)
