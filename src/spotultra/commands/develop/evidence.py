import json
from datetime import datetime, timezone
from pathlib import Path

import yaml

from ... import config
from ...core import naming
from ...core.project import REPORT_FILE, Project
from ...exchange import layout, runs
from ..shared import connect, publish, session, state, target
from .verify import VERIFY_FILE

EVIDENCE_DIR = "evidence"
WORKFLOW_NOTES = {
    "prototype": "prototype: deployed, bound and refreshed for the user's review; not hardened (no checks or schedule)",
    "production": "production: checks, reconciliation and schedule are in scope",
}
_MODEL_KEYS = tuple(layout.names()["members"]["model_evidence"])
_REFRESH_KEYS = tuple(layout.names()["members"]["refresh_evidence"])
_SCHEDULE_KEYS = tuple(layout.names()["members"]["schedule_evidence"])
_REPORT_KEYS = tuple(layout.names()["members"]["report_evidence"])


def gather(project: Project, work: target.Work) -> dict:
    names = layout.names()
    records, members, evidence = names["records"], names["members"], names["evidence"]
    found = target.resolve(project)
    report = state.item(project, publish.REPORT_KIND) if project.report_only else {}
    asks = [runs.Ask(role, found.arguments(), own=found.own) for role in ("model", "data_sources", "history", "schedule")]
    if not project.report_only:
        asks.append(runs.Ask("connections"))
    elif report.get(records["item_id"]):
        asks.append(
            runs.Ask(
                "report",
                {"workspace": report.get(records["workspace_id"]) or project.workspace, "item": report[records["item_id"]]},
                own=publish.REPORT_KIND,
            )
        )
    work.labelled = True
    answers = work.round(asks)
    model = answers[0].answer(*layout.item_place("model")) or {}
    work.label = str(model.get(target.member("model_name")) or "") or None
    inspected = {
        records["workspace_id"]: found.workspace_id,
        records["model_id"]: found.model_id,
        evidence["model"]: _pick(model, _MODEL_KEYS),
        evidence["datasources"]: [
            {evidence["type"]: d.get(members["datasource_type"]), **(d.get(members["connection_details"]) or {})}
            for d in answers[1].answer(*layout.item_place("data_sources")) or []
        ],
        evidence["refresh_history"]: _history(answers[2].answer(*layout.item_place("history")) or []),
        evidence["refresh_schedule"]: {
            k: evidence["list_separator"].join(v) if isinstance(v, list) else v
            for k, v in _pick(answers[3].answer(*layout.item_place("schedule")) or {}, _SCHEDULE_KEYS).items()
        },
    }
    if project.report_only:
        if report.get(records["item_id"]):
            deployed = answers[4].answer(*layout.item_place("report")) or {}
            inspected[evidence["report"]] = _pick(deployed, _REPORT_KEYS)
            inspected[evidence["report_bound_to_intended_model"]] = deployed.get(target.member("report_dataset")) == found.model_id
        elif project.path(REPORT_FILE).exists():
            default_name = naming.item(publish.REPORT_KIND, project.dir, project.name, project.requirement)
            spec = yaml.safe_load(project.path(REPORT_FILE).read_text()) or {}
            inspected[evidence["report"]] = {
                evidence["name"]: spec.get(config.data("project", "spec-keys.yaml")["report.yaml"]["name"], default_name),
                evidence["deployed"]: False,
            }
        binding = _referenced(project)
    else:
        binding = [vars(m) for m in connect.plan(answers[1], answers[4], connect.named(project))]
    return {"inspected": inspected, "binding": binding}


def _pick(data, keys: tuple[str, ...]):
    return {k: data[k] for k in keys if isinstance(data, dict) and data.get(k) not in (None, "", [])}


def _history(entries: list[dict]) -> list[dict]:
    out, explained = [], False
    exception, error = layout.names()["members"]["refresh_exception"], layout.names()["evidence"]["error"]
    for entry in entries:
        item = _pick(entry, _REFRESH_KEYS)
        if not explained and isinstance(entry, dict) and entry.get(exception):
            item[error] = _error(entry[exception])
            explained = True
        out.append(item)
    return out


def _error(raw: str) -> str:
    if raw:
        names, texts = layout.names(), layout.texts()["evidence"]
        described, coded = names["members"]["error_description"], names["members"]["error_code"]
        limit = int(names["limits"]["evidence_error_chars"])
        try:
            data = json.loads(raw)
        except ValueError:
            data = {described: str(raw)}
        description = " ".join(str(data.get(described) or data.get(coded) or "").split())
        more = texts["more"] if len(description) > limit else ""
        return texts["error"].format(code=data.get(coded, texts["no_code"]), description=description[:limit], more=more)
    return ""


def run(project: Project, work: target.Work, ship_result: dict | None = None, gathered: dict | None = None) -> dict:
    gathered = gathered or gather(project, work)
    inspected, binding = gathered["inspected"], gathered["binding"]
    folder = project.work / EVIDENCE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    verify_file = project.work / VERIFY_FILE
    verified = json.loads(verify_file.read_text()) if verify_file.exists() else None
    files = {"inspect.json": inspected, "binding.json": binding, "state.json": state.read(project)}
    if verified is not None:
        files["verify.json"] = verified
    for name, data in files.items():
        (folder / name).write_text(json.dumps(data, indent=1, default=str) + "\n")
    if ship_result is not None:
        files["ship.json"] = save_ship(folder, ship_result)
    kept = ["ship.json (kept from the last ship)"] if ship_result is None and (folder / "ship.json").exists() else []
    now = datetime.now(timezone.utc)
    started = session.current_start()
    elapsed = (now - _time(started)).total_seconds() if started else None
    stages = (ship_result or {}).get("stages")
    runs_logged = session.run_log(project, now.isoformat(timespec="milliseconds").replace("+00:00", "Z"), elapsed, stages)
    readme = layout.names()["evidence"]["readme"]
    (folder / readme).write_text(_readme(project, inspected, binding, verified, runs_logged))
    return {layout.names()["result"]["evidence"]: str(folder), layout.names()["result"]["files"]: sorted([*files, readme]) + kept}


def _referenced(project: Project) -> dict:
    return {
        "referenced_model": project.model,
        "model_workspace": project.model_workspace or project.workspace,
        "managed_here": False,
        "note": "this report project binds to a deployed semantic model; the model's data source bindings are recorded by the model's own project",
    }


def save_ship(folder: str | Path, ship_result: dict) -> dict:
    (Path(folder) / "ship.json").write_text(json.dumps(ship_result, indent=1, default=str) + "\n")
    return ship_result


def _readme(project: Project, inspected: dict, binding, verified: dict | None, runs: list[dict]) -> str:
    lines = [f"# Evidence: {project.name}", "", "## Deployed items", ""]
    lines.append(f"- Workspace: `{inspected['workspace_id']}`")
    lines.append(f"- Semantic model: `{inspected['model_id']}` ({inspected['model'].get('name', '')})")
    report = inspected.get("report") or {}
    if report.get("id"):
        lines.append(f"- Report: `{report['id']}` ({report.get('name', '')}), bound to the model: {inspected.get('report_bound_to_intended_model')}")
        if report.get("webUrl"):
            lines.append(f"- Report URL: {report['webUrl']}")
    refreshes = inspected.get("refresh_history") or []
    if refreshes:
        last = refreshes[0]
        lines.append(f"- Last refresh: {last.get('status')} ({last.get('startTime', '')} → {last.get('endTime', '')})")
    if project.report_only:
        lines.append(f"- The semantic model is referenced ({project.model_workspace or project.workspace} / {project.model}); this project does not manage it")
    else:
        lines.append(f"- Workflow: {WORKFLOW_NOTES[project.workflow]}")
        lines += ["", "## Data source binding", "", "| type | path | connection | connectivity |", "|---|---|---|---|"]
        lines += [
            f"| {b.get('type')} | {b.get('path')} | {b.get('connection_name') or b.get('connection_id') or b.get('reason')} | {b.get('connectivity')} |"
            for b in binding
        ]
    if verified is not None:
        checks = verified.get("checks") or []
        failed = [c for c in checks if c.get("status") != "pass"]
        visuals = verified.get("visuals") or {}
        lines += ["", "## Verification", ""]
        if not project.report_only:
            lines.append(f"- Measures: {verified.get('measures')}, errors: {len(verified.get('measure_errors') or {})}")
            lines.append(f"- Calculated column errors: {len(verified.get('column_errors') or {})}")
        lines.append(f"- Checks: {len(checks) - len(failed)} passed, {len(failed)} failed or errored")
        lines += [f"  - {c['name']}: {c.get('status')} (got {c.get('got')}, expect {c.get('expect')}) {c.get('detail', '')}".rstrip() for c in failed]
        if visuals:
            lines.append(f"- Visuals: {visuals.get('ok', 0)} ok, {len(visuals.get('empty') or [])} empty, {len(visuals.get('errors') or [])} errors")
    if runs:
        lines += [
            "",
            "## Elapsed time (from .spotultra/runlog.jsonl)",
            "",
            "| command | start (UTC) | end (UTC) | seconds | outcome |",
            "|---|---|---|---:|---|",
        ]
        lines += [f"| {_cell(_argv(r))} | {r['start']} | {r['end']} | {round(r['seconds'], 1)} | {_cell(r['outcome'])} |" for r in runs]
        total = (max(_time(r["end"]) for r in runs) - min(_time(r["start"]) for r in runs)).total_seconds()
        lines += [
            "",
            f"Wall time from the first to the last command: {round(total)} s; time inside spotultra commands: {round(sum(r['seconds'] for r in runs))} s.",
        ]
        lines.append("Token usage is not visible to spotultra; the run log covers time only.")
        shipped = next((r for r in reversed(runs) if r.get("stages")), None)
        if shipped:
            shipped = {**shipped, layout.names()["run_log"]["seconds"]: _spent(runs, shipped)}
            outside = max(shipped["seconds"] - sum(shipped["stages"].values()), 0.0)
            lines += ["", f"## Ship stages ({_cell(_argv(shipped))}, {shipped['start']})", "", "| stage | seconds |", "|---|---:|"]
            lines += [f"| {_cell(name)} | {seconds:.1f} |" for name, seconds in shipped["stages"].items()]
            lines += [f"| outside stages | {outside:.1f} |", f"| total | {shipped['seconds']:.1f} |"]
            if "evidence" not in shipped["stages"]:
                lines += ["", "This README is written during the evidence stage, so that stage's time is counted under outside stages here; ship.json has it."]
    return "\n".join(lines) + "\n"


def _spent(runs: list[dict], shipped: dict) -> float:
    paused = set(layout.texts()["keys"].values())
    log = layout.names()["run_log"]
    index = next(i for i, run in enumerate(runs) if run is shipped or run == shipped)
    seconds = shipped[log["seconds"]]
    while index > 0 and runs[index - 1][log["command"]] == shipped[log["command"]] and runs[index - 1][log["outcome"]] in paused:
        index -= 1
        seconds += runs[index][log["seconds"]]
    return seconds


def _argv(run: dict) -> str:
    text = " ".join(run.get("argv") or [run["command"]])
    return text if len(text) <= 80 else text[:79] + "…"


def _cell(text) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def register(command) -> None:
    command("evidence", exchange=True)


def invoke(args):
    project = session.open_project(args.project)
    return run(project, target.Work(session.project_run(project, args), project.report_only))
