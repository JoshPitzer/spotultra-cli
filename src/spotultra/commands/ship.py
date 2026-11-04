import time
from collections.abc import Callable
from pathlib import Path

from ..core import pbip
from ..core.model.semantic import Model
from ..core.project import REPORT_FILE, Project
from ..errors import ProjectError, ServiceError, SpotUltraError
from ..service import fabric, powerbi
from . import check, connect, evidence, operate, publish, remediation, state, target, verify

STAGES = ("model", "checks", "report", "verify")


def run(
    project: Project,
    start: str = "model",
    until: str = "verify",
    refresh: bool = False,
    rebind: bool = False,
    force: bool = False,
    replace: bool = False,
    log: Callable[[str], None] = print,
) -> dict:
    active = STAGES[STAGES.index(start) : STAGES.index("checks" if until == "model" else until) + 1]
    if not active:
        raise ProjectError(f"--from {start} comes after --until {until}")
    if project.report_only:
        if until == "model" or refresh or rebind:
            target.refuse_model_commands(project, "the model stage")
        active = tuple(s for s in active if s in ("report", "verify"))
    stages: dict[str, float] = {}
    result: dict = {"stages": stages}
    verified: dict = {}
    timed = _Timer(stages)
    try:
        found = timed("model shape", target.resolve, project) if project.report_only else None
        loaded = (timed("model shape", target.read_shape, found), []) if found else None
        result["check"] = timed("check", check.run, project, loaded[0] if loaded else None)
        workspace = timed("workspace", fabric.workspace_id, project.workspace)
        loaded = loaded or timed("build", publish.load_model, project)
        if "model" in active:
            result["model"] = timed("model", _model, project, workspace, loaded, refresh, rebind, force, replace)
            log(f"model: {'skipped (unchanged)' if result['model'].get('skipped') else 'deployed'}")
            if result["model"].get("refresh", {}).get("status") not in (None, "Completed"):
                result["stopped"] = "model refresh did not complete"
                return _finish(project, result, verified, timed)
        if "checks" in active:
            verified = timed("checks", verify.run, project, include_report=False, full=True, parts=("columns", "measures", "checks"))
            failed = [c for c in verified.get("checks") or [] if c["status"] != "pass"]
            errors = {"column_errors": verified["column_errors"], "measure_errors": verified["measure_errors"]}
            result["checks"] = {**errors, "passed": len(verified.get("checks") or []) - len(failed), "failed": failed}
            counts = f"{len(verified['column_errors'])} column errors, {len(verified['measure_errors'])} measure errors"
            log(f"checks: {result['checks']['passed']} passed, {len(failed)} failed, {counts}")
            if failed or any(errors.values()):
                result["stopped"] = _stopped(verified["column_errors"], bool(failed or verified["measure_errors"]))
                return _finish(project, result, verified, timed)
            if until == "model" and not project.path(REPORT_FILE).exists() and not project.requirement:
                log(operate.leaf("report", project))
        if "report" in active and project.path(REPORT_FILE).exists():
            result["report"] = timed("report", _report, project, workspace, loaded[0], force, replace, found)
            built = result["report"].get("visuals")
            log(f"report: {'skipped (unchanged)' if result['report'].get('skipped') else 'deployed'}, {built} visuals built (verify queries data visuals only)")
        if "verify" in active:
            parts = ("visuals",) if "checks" in active or project.report_only else ("columns", "measures", "checks", "visuals")
            seen = timed("verify", verify.run, project, full=True, parts=parts)
            verified = verify.merge(verified, seen) if verified else seen
        if "report" in result and "verify" in active:
            result["workflow"] = project.workflow
            result["next"] = _handover(project, workspace, result, verified, loaded[0].name, found)
            log(result["next"])
        elif "checks" in active and project.requirement and not project.report_only:
            result["workflow"] = project.workflow
            result["next"] = _model_handover(project, result, verified, loaded[0].name)
            log(result["next"])
    except Exception as e:
        result["failed"] = f"{timed.current}: {' '.join(str(e).split())[:300]}"
        if (set(stages) - {timed.current}) & set(STAGES):
            try:
                _finish(project, result, verified, timed)
            except Exception as also:
                result["evidence"] = f"not written: {also}"[:300]
        e.partial = result
        raise
    return _finish(project, result, verified, timed)


def _handover(project: Project, workspace: str, result: dict, verified: dict, model_name: str, found: target.ModelTarget | None = None) -> str:
    report = result["report"]
    url = report.get("url") or powerbi.report_url(workspace, report["id"])
    model_id = (found.model_id if found else None) or result.get("model", {}).get("id") or state.item(project, "SemanticModel", model_name).get("item_id")
    ids = f"report {report['id']}" + (f", model {model_id}" if model_id else "")
    visuals = verified.get("visuals") or {}
    problems = len(visuals.get("errors") or []) + len(verified.get("measure_errors") or {}) + len(verified.get("column_errors") or {})
    if project.report_only and project.workflow != "prototype":
        return f"production ship complete: {url} ({ids}); {problems} errors; evidence: {result.get('evidence', '')}"
    if project.workflow == "prototype":
        return (
            f"prototype ready for review: {url} ({ids}); {problems} errors. STOP: give the user the URL, the ids, what was built and the "
            "decisions taken, then wait for their review. Revise by editing the files and shipping again. No checks, reconciliation or "
            "schedule until the user asks for production hardening: `spotultra workflow production`"
        )
    checks = result.get("checks") or {}
    passed, failed = checks.get("passed", 0), len(checks.get("failed") or [])
    return f"production ship complete: {url} ({ids}); {passed} checks passed, {failed} failed, {problems} errors; evidence: {result.get('evidence', '')}"


def _model_handover(project: Project, result: dict, verified: dict, model_name: str) -> str:
    model_id = result.get("model", {}).get("id") or state.item(project, "SemanticModel", model_name).get("item_id")
    problems = len(verified.get("measure_errors") or {}) + len(verified.get("column_errors") or {})
    checks = result.get("checks") or {}
    return (
        f"model ready: {model_name} in workspace {project.workspace} (model {model_id}); {checks.get('passed', 0)} checks passed, {problems} errors. "
        f'The interactive report is a project of its own: run `spotultra init --requirement {project.requirement} --model "{model_name}" '
        f"--workspace {project.workspace}` (it prints the new folder), then from that folder `spotultra dictionary`, write report.yaml and `spotultra ship`; "
        "`spotultra guide report-project` explains. Never put report.yaml here"
    )


def _stopped(column_errors: dict, failed: bool) -> str:
    named = [f"calculated column {name}: {' '.join(error.split())}" for name, error in column_errors.items()]
    return "; ".join([*named, "checks or measures failed; fix them and run ship again" if failed else "fix them and run ship again"])


class _Timer:
    def __init__(self, stages: dict[str, float]):
        self.stages, self.current = stages, ""

    def __call__(self, name: str, fn: Callable, *args, **kwargs):
        self.current, started = name, time.perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            self.stages[name] = self.stages.get(name, 0.0) + time.perf_counter() - started


def _finish(project: Project, result: dict, verified: dict, timed: _Timer) -> dict:
    if verified:
        saved = timed("verify save", verify.save, project, verified)
        result["verify"] = verify.summary(verified, str(saved))
        if "checks" in result:
            result["verify"].pop("checks", None)
            result["verify"]["checks_ref"] = "#/checks"
    summary = remediation.build(result)
    result["remediation"] = {"failures": len(summary["failures"])}
    try:
        result["evidence"] = timed("evidence", evidence.run, project, result)["evidence"]
        evidence.save_ship(result["evidence"], result)
        result["remediation"]["file"] = str(remediation.save(project, result["evidence"], summary))
    except SpotUltraError as e:
        result["evidence"] = f"not written: {e}"[:300]
        result["remediation"]["file"] = str(remediation.save(project, None, summary))
    return result


def _model(project: Project, workspace: str, loaded: tuple, refresh: bool, rebind: bool, force: bool, replace: bool) -> dict:
    built = publish.build_model(project, loaded)
    folder = Path(built["folder"])
    _, name = pbip.identify(folder)
    digest = pbip.digest(pbip.parts(folder))
    known = state.item(project, "SemanticModel", name)
    existing = fabric.find(workspace, "SemanticModel", name)
    unchanged = existing and known.get("workspace_id") == workspace and known.get("item_id") == existing and known.get("definition_sha256") == digest
    if unchanged and not force:
        latest = powerbi.latest_refresh(workspace, existing) or {}
        if latest.get("status") == "Unknown":
            latest = powerbi.wait_refresh(workspace, existing)
        if latest.get("status") == "Completed" and _covers(latest, known):
            result = {"model": name, "id": existing, "skipped": "definition unchanged and last refresh completed after the deploy"}
            if _binding_changed(project, workspace, existing, name, known):
                result["rebound"] = "the project's connection differs from the one bound"
                rebind = refresh = True
            if rebind:
                result["connections"] = connect.bind(workspace, existing, project.connection)
                state.record(project, "SemanticModel", name, connection_setting=project.connection, connection_ids=connect.bound_ids(result["connections"]))
            if refresh:
                result["refresh"] = powerbi.refresh(workspace, existing)
                publish.record_refresh(project, name, result["refresh"])
            return result
    return publish.deploy_model(project, refresh=True, replace=replace, built=built)


def _report(project: Project, workspace: str, model: Model, force: bool, replace: bool, found: target.ModelTarget | None = None) -> dict:
    if found is None:
        model_id = fabric.find(workspace, "SemanticModel", model.name)
        if not model_id:
            raise ServiceError(f"semantic model '{model.name}' is not deployed; run ship from the model stage")
        found = target.ModelTarget(workspace, model_id, model.name)
    model_id = found.model_id
    built = publish.build_report(project, model_id, fabric.workspace_name(found.workspace_id), model)
    folder = Path(built["folder"])
    _, name = pbip.identify(folder)
    digest = pbip.digest(pbip.parts(folder))
    known = state.item(project, "Report", name)
    existing = fabric.find(workspace, "Report", name)
    summary = {"pages": built["pages"], "visuals": built["visuals"], **({"warnings": built["warnings"]} if built.get("warnings") else {})}
    unchanged = existing and known.get("workspace_id") == workspace and known.get("item_id") == existing and known.get("definition_sha256") == digest
    if not force and unchanged and powerbi.report(workspace, existing).get("datasetId") == model_id:
        return {"report": name, "id": existing, "skipped": "definition unchanged and bound to the model", **summary}
    item = publish.deploy_folder(workspace, folder, project, replace)
    state.record(project, "Report", name, model_id=model_id)
    return {"report": name, "id": item["id"], "created": item["created"], **summary, "url": powerbi.report_url(workspace, item["id"])}


def _binding_changed(project: Project, workspace: str, model_id: str, name: str, known: dict) -> bool:
    if "connection_ids" not in known:
        return False
    if known.get("connection_setting") != project.connection:
        return True
    planned = sorted(m.connection_id or "" for m in connect.plan(workspace, model_id, project.connection))
    return planned != known["connection_ids"]


def _covers(latest: dict, known: dict) -> bool:
    recorded, current = known.get("refresh_id"), latest.get("id")
    if isinstance(recorded, int) and isinstance(current, int):
        return current >= recorded
    recorded_request = known.get("refresh_request_id")
    return bool(recorded_request) and latest.get("requestId") == recorded_request
