import json
from datetime import datetime, timezone
from pathlib import Path

from ...core.project import WORK_DIR, Project
from ..operate import inspect
from ..shared import publish, session, state
from .verify import VERIFY_FILE

EVIDENCE_DIR = "evidence"
WORKFLOW_NOTES = {
    "prototype": "prototype: deployed, bound and refreshed for the user's review; not hardened (no checks or schedule)",
    "production": "production: checks, reconciliation and schedule are in scope",
}


def run(project: Project, ship_result: dict | None = None) -> dict:
    folder = project.path(WORK_DIR) / EVIDENCE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    inspected = inspect.run(project)
    binding = _referenced(project) if project.report_only else publish.connection_plan(project)
    verify_file = project.path(WORK_DIR) / VERIFY_FILE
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
    runs = session.run_log(project.dir, now.isoformat(timespec="milliseconds").replace("+00:00", "Z"), elapsed, stages)
    (folder / "README.md").write_text(_readme(project, inspected, binding, verified, runs))
    return {"evidence": str(folder), "files": sorted([*files, "README.md"]) + kept}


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
            outside = max(shipped["seconds"] - sum(shipped["stages"].values()), 0.0)
            lines += ["", f"## Ship stages ({_cell(_argv(shipped))}, {shipped['start']})", "", "| stage | seconds |", "|---|---:|"]
            lines += [f"| {_cell(name)} | {seconds:.1f} |" for name, seconds in shipped["stages"].items()]
            lines += [f"| outside stages | {outside:.1f} |", f"| total | {shipped['seconds']:.1f} |"]
            if "evidence" not in shipped["stages"]:
                lines += ["", "This README is written during the evidence stage, so that stage's time is counted under outside stages here; ship.json has it."]
    return "\n".join(lines) + "\n"


def _argv(run: dict) -> str:
    text = " ".join(run.get("argv") or [run["command"]])
    return text if len(text) <= 80 else text[:79] + "…"


def _cell(text) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def register(command) -> None:
    command("evidence")


def invoke(args):
    return run(session.open_project(args.project))
