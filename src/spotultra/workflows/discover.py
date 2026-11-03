from collections.abc import Callable
from pathlib import Path

from ..core import library, pbip
from ..core.discovery import draft, joins, models, profile, render
from ..core.model import tmdl
from ..core.project import MODEL_FILE, PROFILE_FILE, WORK_DIR, Project, resolve_source
from ..errors import ProjectError, ServiceError
from ..service import fabric, powerbi
from . import connect, operate, publish, state, target


def run(project: Project, log: Callable[[str], None] = print, replace: bool = False) -> dict:
    target.refuse_model_commands(project, "discover")
    workspace = fabric.workspace_id(project.workspace)
    source = resolve_source(project)
    work = project.path(WORK_DIR) / "discovery"
    model = models.model(f"{project.name} Discovery", source, source.get("sample_rows"))
    folder = tmdl.write(model, work)
    model_id, refresh_key = _resumable(project, workspace, model.name, folder)
    result = {}
    if model_id:
        result["resumed"] = f"resumed from refresh {refresh_key}"
        log(result["resumed"])
    else:
        item = publish.deploy_folder(workspace, folder, project, replace)
        model_id = item["id"]
        for bound in connect.bind(workspace, model_id, project.connection):
            log(f"connection: {bound['path']} -> {bound['connection']}")
        refreshed = _refresh(workspace, model_id)
        publish.record_refresh(project, model.name, refreshed)
        refresh_key = _refresh_key(refreshed)

    def query(text: str) -> list[dict]:
        return powerbi.execute_dax(workspace, model_id, text)

    listed = query(f"EVALUATE '{models.TABLES}'")
    if not listed:
        raise ServiceError("the source listed no tables; check the source params")
    _unique(listed, source.get("list_columns") or [])
    freshness = {r["Name"]: r["LastModifiedUtc"] for r in query(f"EVALUATE '{models.FRESHNESS}'")} if source.get("freshness_m") else {}
    schema, rows, stats = query(f"EVALUATE '{models.SCHEMA}'"), query(f"EVALUATE '{models.ROWS}'"), query(profile.stats_query())
    notes = []
    try:
        presence, samples = query(profile.presence_query()), query(profile.sample_query())
    except ServiceError as e:
        presence, samples = None, None
        notes.append(f"type hints unavailable: {_short(e)}")
    try:
        times, pairs = query(f"EVALUATE '{models.TIMES}'"), query(f"EVALUATE '{models.PAIRS}'")
    except ServiceError as e:
        times, pairs = None, None
        notes.append(f"time-of-day profile unavailable: {_short(e)}")
    latest = None
    if times is not None and freshness:
        try:
            latest = query(profile.recency_query())
        except ServiceError as e:
            notes.append(f"data recency unavailable: {_short(e)}")
    profiles = profile.summarize(listed, schema, rows, stats, freshness, presence, samples, times, pairs, latest)
    log(f"profiled {len(profiles)} tables")
    pairs = joins.candidates(profiles)
    try:
        found = joins.confirmed(pairs, [r for q in joins.queries(pairs) for r in query(q)])
    except ServiceError as e:
        found = []
        notes.append(f"joins unavailable: {_short(e)}")
    summary = {"model_id": model_id, "notes": notes, "tables": profiles, "joins": found}
    recency = profile.recency(profiles, int((library.rules().get("recency") or {}).get("gap_days", 0)))
    if recency:
        summary["recency"] = recency
    project.path(PROFILE_FILE).write_text(render.markdown(project.name, summary))
    (work / "profile.json").write_text(render.to_json(summary))
    state.record(project, "SemanticModel", model.name, profiled_refresh_id=refresh_key)
    drafted = project.path(MODEL_FILE) if not project.path(MODEL_FILE).exists() else work / "model.draft.yaml"
    drafted.write_text(draft.model_yaml(project.name, summary, source))
    result.update(model_id=model_id, tables=len(profiles), joins=len(found), profile=str(project.path(PROFILE_FILE)), draft=str(drafted))
    log(f"model draft: {drafted} (typed columns, relationships, Date and freshness tables; rename, drop, label, then add measures)")
    log(operate.leaf("model", project))
    return {**result, **({"notes": notes} if notes else {})}


def _resumable(project: Project, workspace: str, name: str, folder: Path) -> tuple[str | None, object]:
    known = state.item(project, "SemanticModel", name)
    key = known.get("refresh_id") if known.get("refresh_id") is not None else known.get("refresh_request_id")
    if key is None or known.get("profiled_refresh_id") == key or known.get("workspace_id") != workspace:
        return None, None
    if known.get("definition_sha256") != pbip.digest(pbip.parts(Path(folder))):
        return None, None
    existing = fabric.find(workspace, "SemanticModel", name)
    return (existing, key) if existing and existing == known.get("item_id") else (None, None)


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


def _refresh(workspace: str, model_id: str) -> dict:
    result = powerbi.refresh(workspace, model_id)
    if result["status"] == "Completed":
        return result
    error = result.get("error") or ""
    if "DynamicDataSources" in error:
        error += "\ndata source arguments must be parameters or literals, not computed values"
    raise ServiceError(f"refresh {result['status']}: {error}")
