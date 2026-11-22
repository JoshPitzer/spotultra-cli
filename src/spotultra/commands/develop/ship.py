import time
from collections.abc import Callable
from pathlib import Path

from ...core import pbip, settings
from ...core.model.semantic import Model
from ...core.project import REPORT_FILE, Project
from ...core.report import writer as report_writer
from ...errors import Pause, ProjectError, SpotUltraError
from ...exchange import instructions, layout, runs
from ..shared import connect, publish, session, state, target
from . import check, evidence, remediation, verify

STAGES = ("model", "checks", "report", "verify")


def run(
    project: Project,
    work: target.Work,
    start: str = "model",
    until: str = "verify",
    refresh: bool = False,
    rebind: bool = False,
    force: bool = False,
    replace: dict | None = None,
    log: Callable[[str], None] = print,
) -> dict:
    active = STAGES[STAGES.index(start) : STAGES.index("checks" if until == "model" else until) + 1]
    if not active:
        raise ProjectError(f"--from {start} comes after --until {until}")
    if project.report_only:
        if until == "model" or refresh or rebind:
            target.refuse_model_commands(project, "the model stage")
        active = tuple(s for s in active if s in ("report", "verify"))
    else:
        if start != "model":
            raise ProjectError(
                f"--from {start}: a semantic model project has no report stage; the interactive report is its own project (`spotultra guide report-project`)"
            )
        active = ("model", "checks")
    stages: dict[str, float] = work.run.times()
    result: dict = {"stages": stages}
    timed = _Timer(stages)
    try:
        return _ship(project, work, active, refresh, rebind, force, replace, log, result, timed)
    except Pause:
        work.run.add_times(timed.fresh)
        raise


def _ship(project, work, active, refresh, rebind, force, replace, log, result, timed) -> dict:
    names = layout.names()
    keys, named = names["result"], names["stages"]
    stages, verified = result[keys["stages"]], {}
    try:
        found = target.resolve(project) if project.report_only else None
        loaded = (timed(named["shape"], lambda: work.shape(found)[0]), []) if found else None
        result[keys["check"]] = timed(named["check"], check.run, project, work, loaded[0] if loaded else None)
        workspace = project.workspace
        loaded = loaded or timed("build", publish.load_model, project)
        if named["model"] in active:
            result[keys["model"]] = timed(named["model"], _model, project, work, workspace, loaded, refresh, rebind, force, replace)
            log(f"model: {'skipped (unchanged)' if result['model'].get('skipped') else 'deployed'}")
            status = result[keys["model"]].get(keys["refresh"], {}).get(target.member("refresh_status"))
            if status not in (None, target.member("refresh_completed")):
                result["stopped"] = "model refresh did not complete"
                return _finish(project, work, result, verified, timed)
        if "checks" in active:
            verified = timed(named["checks"], verify.run, project, work, include_report=False, full=True, parts=("columns", "measures", "checks"))
            failed = [c for c in verified.get("checks") or [] if c["status"] != "pass"]
            errors = {"column_errors": verified["column_errors"], "measure_errors": verified["measure_errors"]}
            result["checks"] = {**errors, "passed": len(verified.get("checks") or []) - len(failed), "failed": failed}
            counts = f"{len(verified['column_errors'])} column errors, {len(verified['measure_errors'])} measure errors"
            log(f"checks: {result['checks']['passed']} passed, {len(failed)} failed, {counts}")
            if failed or any(errors.values()):
                result["stopped"] = _stopped(verified["column_errors"], bool(failed or verified["measure_errors"]))
                return _finish(project, work, result, verified, timed)
        if "report" in active:
            result[keys["report"]] = timed(named["report"], _report, project, work, workspace, loaded[0], force, replace, found)
            built = result["report"].get("visuals")
            log(f"report: {'skipped (unchanged)' if result['report'].get('skipped') else 'deployed'}, {built} visuals built (verify queries data visuals only)")
        if "verify" in active:
            verified = timed(named["verify"], verify.run, project, work, full=True, parts=("visuals",))
        if "report" in result and "verify" in active:
            result["workflow"] = project.workflow
            result[keys["next"]] = _handover(project, result, verified, found)
            log(result["next"])
        elif "checks" in active:
            result["workflow"] = project.workflow
            result["next"] = _model_handover(project, result, verified, loaded[0].name)
            log(result["next"])
    except Exception as e:
        result["failed"] = f"{timed.current}: {' '.join(str(e).split())[:300]}"
        if (set(stages) - {timed.current}) & set(STAGES):
            try:
                _finish(project, work, result, verified, timed)
            except Exception as also:
                result["evidence"] = f"not written: {also}"[:300]
        e.partial = result
        raise
    return _finish(project, work, result, verified, timed)


def _handover(project: Project, result: dict, verified: dict, found: target.ModelTarget) -> str:
    report = result["report"]
    url = report.get(layout.names()["result"]["url"])
    ids = f"report {report['id']}, model {found.model_id}"
    problems = len((verified.get("visuals") or {}).get("errors") or [])
    if project.workflow != "prototype":
        return f"production ship complete: {url} ({ids}); {problems} errors; evidence: {result.get('evidence', '')}"
    return (
        f"prototype ready for review: {url} ({ids}); {problems} errors. STOP: give the user the URL, the ids, what was built and the "
        "decisions taken, then wait for their review. Revise by editing the files and shipping again. No checks, reconciliation or "
        "schedule until the user asks for production hardening: `spotultra workflow production`"
    )


def _model_handover(project: Project, result: dict, verified: dict, model_name: str) -> str:
    names = layout.names()
    keys = names["result"]
    model_id = result.get(keys["model"], {}).get(keys["id"]) or state.item(project, publish.MODEL_KIND).get(names["records"]["item_id"])
    problems = len(verified.get("measure_errors") or {}) + len(verified.get("column_errors") or {})
    checks = result.get("checks") or {}
    return instructions.text(
        "ship_model_ready",
        name=model_name,
        workspace=project.workspace,
        model=model_id,
        passed=checks.get(names["verify"]["passed"], 0),
        problems=problems,
        requirement=project.requirement or layout.texts()["placeholders"]["requirement"],
    )


def _stopped(column_errors: dict, failed: bool) -> str:
    named = [f"calculated column {name}: {' '.join(error.split())}" for name, error in column_errors.items()]
    return "; ".join([*named, "checks or measures failed; fix them and run ship again" if failed else "fix them and run ship again"])


class _Timer:
    def __init__(self, stages: dict[str, float]):
        self.stages, self.current, self.fresh = stages, "", {}

    def __call__(self, name: str, fn: Callable, *args, **kwargs):
        self.current, started = name, time.perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            spent = time.perf_counter() - started
            self.stages[name] = self.stages.get(name, 0.0) + spent
            self.fresh[name] = self.fresh.get(name, 0.0) + spent


def _finish(project: Project, work: target.Work, result: dict, verified: dict, timed: _Timer) -> dict:
    try:
        gathered, problem = evidence.gather(project, work), None
    except SpotUltraError as e:
        gathered, problem = None, e
    if verified:
        saved = timed("verify save", verify.save, project, verified)
        result["verify"] = verify.summary(verified, str(saved))
        if "checks" in result:
            result["verify"].pop("checks", None)
            result["verify"]["checks_ref"] = "#/checks"
    summary = remediation.build(result)
    result["remediation"] = {"failures": len(summary["failures"])}
    try:
        if problem is not None:
            raise problem
        shipped = layout.names()["result"]["evidence"]
        result[shipped] = timed(layout.names()["stages"]["evidence"], evidence.run, project, work, result, gathered)[shipped]
        evidence.save_ship(result["evidence"], result)
        result["remediation"]["file"] = str(remediation.save(project, result["evidence"], summary))
    except SpotUltraError as e:
        result["evidence"] = f"not written: {e}"[:300]
        result["remediation"]["file"] = str(remediation.save(project, None, summary))
    return result


def _model(project: Project, work: target.Work, workspace: str, loaded: tuple, refresh: bool, rebind: bool, force: bool, replace: dict | None) -> dict:
    built = publish.build_model(project, loaded)
    folder = Path(built["folder"])
    _, name = pbip.identify(folder)
    digest = pbip.digest(pbip.parts(folder))
    known = state.item(project, publish.MODEL_KIND)
    names = layout.names()
    keys, records, shown = names["decisions"], names["records"], names["result"]
    unchanged = work.decide(
        keys["model_unchanged"],
        lambda: bool(known.get(records["item_id"])) and known.get(records["workspace_id"]) == workspace and known.get(records["definition_sha256"]) == digest,
    )
    if unchanged and not force:
        existing = target.ModelTarget(workspace, str(known.get(records["item_id"])), publish.MODEL_KIND)
        history, sources, connections = work.round(
            [runs.Ask("history", existing.arguments(), own=existing.own), *connect.reads(existing, workspace, existing.own)]
        )
        latest = _latest(history)
        while latest.get(target.member("refresh_status")) == target.member("refresh_pending"):
            [history] = work.round([runs.Ask("history", existing.arguments(), own=existing.own)], wait="repeat_read")
            latest = _latest(history)
        recorded = work.decide(
            keys["refresh_recorded"],
            lambda: {
                records["refresh_id"]: known.get(records["refresh_id"]),
                records["refresh_request_id"]: known.get(records["refresh_request_id"]),
            },
        )
        if latest.get(target.member("refresh_status")) == target.member("refresh_completed") and _covers(latest, recorded):
            result = {shown["model"]: name, shown["id"]: existing.model_id, shown["skipped"]: layout.texts()["skipped"]["model"]}
            binding = work.decide(
                keys["binding_recorded"],
                lambda: (
                    {records["connection_setting"]: known.get(records["connection_setting"]), records["connection_ids"]: known[records["connection_ids"]]}
                    if records["connection_ids"] in known
                    else None
                ),
            )
            matches = connect.plan(sources, connections, connect.named(project))
            if _binding_changed(project, matches, binding):
                result["rebound"] = "the project's connection differs from the one bound"
                rebind = refresh = True
            result.update(publish.bind_and_refresh(project, work, existing, matches, rebind, refresh))
            return result
    return publish.deploy_model(project, work, refresh=True, replace=replace, built=built)


def _latest(history) -> dict:
    found = history.answer(*layout.item_place("history")) or []
    return found[0] if found and isinstance(found[0], dict) else {}


def _report(
    project: Project, work: target.Work, workspace: str, model: Model, force: bool, replace: dict | None, found: target.ModelTarget | None = None
) -> dict:
    if found is None:
        found = target.resolve(project)
    model_id = found.model_id
    spec = report_writer.load(project.path(REPORT_FILE))
    template = settings.report_template(project.dir, project.requirement, project.theme, project.report_template)
    wanted, queries = publish.palette_queries(project, spec, model, template)
    asks = [target.workspace_ask(found.workspace_id)] + ([runs.Ask("queries", found.arguments(), request=queries.request(), own=found.own)] if queries else [])
    answers = work.round(asks)
    members = publish.palette_members(wanted, answers[1]) if queries else {}
    built = publish.build_report(project, work, model, found, target.workspace_name(answers[0]), members)
    folder = Path(built["folder"])
    _, name = pbip.identify(folder)
    digest = pbip.digest(pbip.bind_for_service(pbip.parts(folder), model_id))
    known = state.item(project, publish.REPORT_KIND)
    summary = {"pages": built["pages"], "visuals": built["visuals"], **({"warnings": built["warnings"]} if built.get("warnings") else {})}
    names = layout.names()
    records, shown = names["records"], names["result"]
    unchanged = work.decide(
        names["decisions"]["report_unchanged"],
        lambda: bool(known.get(records["item_id"])) and known.get(records["workspace_id"]) == workspace and known.get(records["definition_sha256"]) == digest,
    )
    if not force and unchanged:
        [deployed] = work.round([runs.Ask("report", {"workspace": workspace, "item": known.get(records["item_id"])}, own=publish.REPORT_KIND)])
        read = deployed.answer(*layout.item_place("report")) or {}
        if read.get(target.member("report_dataset")) == model_id:
            return {
                shown["report"]: name,
                shown["id"]: known.get(records["item_id"]),
                shown["skipped"]: layout.texts()["skipped"]["report"],
                **summary,
                shown["url"]: read.get(target.member("report_url")),
            }
    ask, parts, name = publish.deploy_ask(
        work, lambda: publish.deploy_decision(project, publish.REPORT_KIND, workspace, replace), publish.REPORT_KIND, workspace, folder, model_id
    )
    [deployed] = work.round([ask])
    item_id = publish.recorded_deploy(project, work, deployed, publish.REPORT_KIND, name, workspace, parts, model_id=model_id)
    return {
        shown["report"]: name,
        shown["id"]: item_id,
        shown["created"]: deployed.value("created"),
        **summary,
        shown["url"]: deployed.value("url"),
    }


def _binding_changed(project: Project, matches: list, binding: dict | None) -> bool:
    if binding is None:
        return False
    records = layout.names()["records"]
    if binding.get(records["connection_setting"]) != connect.named(project):
        return True
    planned = sorted(m.connection_id or "" for m in matches)
    return planned != binding[records["connection_ids"]]


def _covers(latest: dict, known: dict) -> bool:
    recorded, current = known.get(layout.names()["records"]["refresh_id"]), latest.get(target.member("refresh_id"))
    if isinstance(recorded, int) and isinstance(current, int):
        return current >= recorded
    recorded_request = known.get("refresh_request_id")
    return bool(recorded_request) and latest.get(target.member("refresh_request")) == recorded_request


def register(command) -> None:
    stages = ["model", "report", "verify"]
    c = command("ship", exchange=True)
    c.arg("--from", dest="start", choices=stages, default="model")
    c.arg("--until", choices=stages, default="verify")
    c.arg("--refresh", action="store_true")
    c.arg("--rebind", action="store_true")
    c.arg("--force", action="store_true")
    c.replace()


def invoke(args):
    project = session.open_project(args.project)
    work = target.Work(session.project_run(project, args), project.report_only)
    return run(project, work, args.start, args.until, args.refresh, args.rebind, args.force, args.replace, session.progress)
