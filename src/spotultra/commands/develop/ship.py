import json
import time
from collections.abc import Callable
from pathlib import Path

from ... import config, datafiles
from ...core import pbip, settings
from ...core.catalog.layout import MODEL_KIND, REPORT_KIND
from ...core.model.semantic import Model
from ...core.project import REPORT_FILE, WORKFLOWS, Project
from ...core.report import writer as report_writer
from ...errors import Pause, ProjectError, SpotUltraError
from ...exchange import instructions, layout, runs
from ..shared import catalog_context, connect, state, target
from ..shared.publish import bind_refresh, building, deploying, deployment, loading, member_palette, refreshing, replacing
from ..shared.session import command_run, opening, output
from . import check, remediation, verify
from .evidence import collection, publication
from .evidence import command as evidence


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["ship"]


def _order() -> tuple[str, ...]:
    return tuple(layout.names()["stage_order"])


def run(
    project: Project,
    work: target.Work,
    start: str | None = None,
    until: str | None = None,
    refresh: bool = False,
    rebind: bool = False,
    force: bool = False,
    replace: dict | None = None,
    log: Callable[[str], None] = print,
) -> dict:
    named, order, texts = layout.names()["stages"], _order(), _texts()
    start = named["model"] if start is None else start
    until = named["verify"] if until is None else until
    active = order[order.index(start) : order.index(named["checks"] if until == named["model"] else until) + 1]
    if not active:
        raise ProjectError(texts["order"].format(start=start, until=until))
    if project.report_only:
        if until == named["model"] or refresh or rebind:
            target.refuse_model_commands(project, texts["model_stage"])
        active = tuple(s for s in active if s in (named["report"], named["verify"]))
    else:
        if start != named["model"]:
            raise ProjectError(texts["no_report_stage"].format(start=start))
        active = (named["model"], named["checks"])
    stages: dict[str, float] = work.run.times()
    result: dict = {layout.names()["result"]["stages"]: stages}
    timed = _Timer(stages)
    try:
        return _ship(project, work, active, refresh, rebind, force, replace, log, result, timed)
    except Pause:
        work.run.add_times(timed.fresh)
        raise


def _ship(project, work, active, refresh, rebind, force, replace, log, result, timed) -> dict:
    names, texts = layout.names(), _texts()
    keys, named, checked = names["result"], names["stages"], names["verify"]
    stages, verified = result[keys["stages"]], {}
    try:
        found = target.resolve(project) if project.report_only else None
        loaded = (timed(named["shape"], lambda: work.shape(found)[0]), []) if found else None
        result[keys["check"]] = timed(named["check"], check.run, project, work, loaded[0] if loaded else None)
        workspace = project.workspace
        loaded = loaded or timed(named["build"], loading.load_model, project)
        if named["model"] in active:
            result[keys["model"]] = timed(named["model"], _model, project, work, workspace, loaded, refresh, rebind, force, replace)
            log(texts["model_line"].format(state=texts["skipped"] if result[keys["model"]].get(keys["skipped"]) else texts["deployed"]))
            refreshed = result[keys["model"]].get(keys["refresh"], {})
            status = refreshed.get(target.member("refresh_status"))
            if status is not None and not refreshing.refresh_succeeded(status):
                result[keys["stopped"]] = _incomplete(refreshed, texts)
                return _finish(project, work, result, verified, timed)
        if named["checks"] in active:
            verified = timed(named["checks"], verify.run, project, work, include_report=False, full=True, parts=("columns", "measures", "checks"))
            failed = [c for c in verified.get(checked["checks"]) or [] if c[checked["status"]] != checked["pass_status"]]
            errors = {checked["column_errors"]: verified[checked["column_errors"]], checked["measure_errors"]: verified[checked["measure_errors"]]}
            result[keys["checks"]] = {**errors, checked["passed"]: len(verified.get(checked["checks"]) or []) - len(failed), checked["failed"]: failed}
            counted = {
                "passed": result[keys["checks"]][checked["passed"]],
                "failed": len(failed),
                "columns": len(verified[checked["column_errors"]]),
                "measures": len(verified[checked["measure_errors"]]),
            }
            log(texts["checks_listed"].format(counts=config.listed(count.format(**counted) for count in texts["check_counts"])))
            if failed or any(errors.values()):
                result[keys["stopped"]] = _stopped(verified[checked["column_errors"]], bool(failed or verified[checked["measure_errors"]]))
                return _finish(project, work, result, verified, timed)
        if named["report"] in active:
            result[keys["report"]] = timed(named["report"], _report, project, work, workspace, loaded[0], force, replace, found)
            built = result[keys["report"]].get(keys["visuals"])
            state = texts["skipped"] if result[keys["report"]].get(keys["skipped"]) else texts["deployed"]
            log(texts["report_line"].format(state=state, built=built))
        if named["verify"] in active:
            verified = timed(named["verify"], verify.run, project, work, full=True, parts=("visuals",))
        if keys["report"] in result and named["verify"] in active:
            result[keys["workflow"]] = project.workflow
            result[keys["next"]] = _handover(project, result, verified, found)
            log(result[keys["next"]])
        elif named["checks"] in active:
            result[keys["workflow"]] = project.workflow
            result[keys["next"]] = _model_handover(project, result, verified, loaded[0].name)
            log(result[keys["next"]])
    except Exception as e:
        result[keys["failed"]] = texts["failed"].format(stage=timed.current, error=_space().join(str(e).split()))
        if (set(stages) - {timed.current}) & set(_order()):
            try:
                _finish(project, work, result, verified, timed)
            except Exception as also:
                result[keys["evidence"]] = texts["not_written"].format(error=also)
        e.partial = result
        raise
    return _finish(project, work, result, verified, timed)


def _handover(project: Project, result: dict, verified: dict, found: target.ModelTarget) -> str:
    names, texts = layout.names(), _texts()
    keys, checked = names["result"], names["verify"]
    report = result[keys["report"]]
    url = report.get(keys["url"])
    ids = texts["ids"].format(report=report[keys["id"]], model=found.model_id)
    problems = len((verified.get(checked["visuals"]) or {}).get(checked["errors"]) or [])
    if project.workflow != WORKFLOWS[0]:
        handover = texts["production_complete"].format(url=url, ids=ids, problems=problems, evidence=result.get(keys["evidence"], ""))
    else:
        handover = texts["prototype_ready"].format(url=url, ids=ids, problems=problems)
    if navigation := report.get(keys["navigation_check"]):
        handover = config.listed([handover, texts["share_navigation_check"].format(check=navigation)])
    return handover


def _model_handover(project: Project, result: dict, verified: dict, model_name: str) -> str:
    names = layout.names()
    keys = names["result"]
    model_id = result.get(keys["model"], {}).get(keys["id"]) or state.item(project, MODEL_KIND).get(names["records"]["item_id"])
    checked = names["verify"]
    problems = len(verified.get(checked["measure_errors"]) or {}) + len(verified.get(checked["column_errors"]) or {})
    checks = result.get(keys["checks"]) or {}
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
    texts, space = _texts(), _space()
    named = [texts["column_error"].format(name=name, error=space.join(error.split())) for name, error in column_errors.items()]
    remark = texts["failed_checks"] if failed else texts["fix_them"]
    return texts["stopped"].format(items=config.listed([*named, remark])) if named else remark


def _space() -> str:
    return config.data(*datafiles.MESSAGES_DEVELOP)["evidence"]["space"]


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
        gathered, problem = collection.gather(project, work), None
    except SpotUltraError as e:
        gathered, problem = None, e
    names = layout.names()
    keys, checked, recorded = names["result"], names["verify"], names["remediation"]
    if verified:
        saved = timed(names["stages"]["verify_save"], verify.save, project, verified)
        result[keys["verify"]] = verify.summary(verified, str(saved))
        if keys["checks"] in result:
            result[keys["verify"]].pop(checked["checks"], None)
            result[keys["verify"]][checked["checks_ref"]] = names["result_pointer"].format(key=keys["checks"])
    summary = remediation.build(result)
    result[keys["remediation"]] = {recorded["failures"]: len(summary[recorded["failures"]])}
    try:
        if problem is not None:
            raise problem
        shipped = keys["evidence"]
        written = timed(names["stages"]["evidence"], evidence.run, project, work, result, gathered)
        result[shipped] = written[shipped]
        result[keys["evidence_files"]] = written[keys["files"]]
        result[keys["answer_files"]] = written[keys["answer_files"]]
        publication.save_ship(result[keys["evidence"]], result)
        result[keys["remediation"]][recorded["summary_file"]] = str(remediation.save(project, result[keys["evidence"]], summary))
    except SpotUltraError as e:
        result[keys["evidence"]] = _texts()["not_written"].format(error=e)
        result[keys["remediation"]][recorded["summary_file"]] = str(remediation.save(project, None, summary))
    return result


def _model(project: Project, work: target.Work, workspace: str, loaded: tuple, refresh: bool, rebind: bool, force: bool, replace: dict | None) -> dict:
    names = layout.names()
    keys, records, shown = names["decisions"], names["records"], names["result"]
    built = building.build_model(project, loaded)
    folder = Path(built[shown["folder"]])
    _, name = pbip.identify(folder)
    digest = pbip.digest(pbip.parts(folder))
    known = state.item(project, MODEL_KIND)
    unchanged = work.decide(
        keys["model_unchanged"],
        lambda: bool(known.get(records["item_id"])) and known.get(records["workspace_id"]) == workspace and known.get(records["definition_sha256"]) == digest,
    )
    if unchanged and not force and not (replace or {}).get(MODEL_KIND):
        existing = target.ModelTarget(workspace, str(known.get(records["item_id"])), MODEL_KIND)
        recorded = work.decide(
            keys["refresh_recorded"],
            lambda: {
                records["refresh_id"]: known.get(records["refresh_id"]),
                records["refresh_request_id"]: known.get(records["refresh_request_id"]),
                records["refresh_status"]: known.get(records["refresh_status"]),
            },
        )
        reads = connect.reads(existing, workspace, existing.own)
        if recorded.get(records["refresh_status"]) == target.member("refresh_not_refreshable"):
            sources, connections = work.round(reads)
            return _skipped(project, work, known, existing, name, sources, connections, rebind, refresh)
        history, sources, connections = work.round([runs.Ask("history", existing.arguments(), own=existing.own), *reads])
        latest = _latest(history)
        while latest.get(target.member("refresh_status")) == target.member("refresh_pending"):
            [history] = work.round([runs.Ask("history", existing.arguments(), own=existing.own)], wait="repeat_read")
            latest = _latest(history)
        if latest.get(target.member("refresh_status")) == target.member("refresh_completed") and _covers(latest, recorded):
            return _skipped(project, work, known, existing, name, sources, connections, rebind, refresh)
    return deployment.deploy_model(project, work, refresh=True, replace=replace, built=built, model=loaded[0])


def _skipped(
    project: Project, work: target.Work, known: dict, existing: target.ModelTarget, name: str, sources, connections, rebind: bool, refresh: bool
) -> dict:
    names = layout.names()
    keys, records, shown = names["decisions"], names["records"], names["result"]
    result = {shown["model"]: name, shown["id"]: existing.model_id, shown["skipped"]: layout.texts()["skipped"]["model"]}
    binding = work.decide(
        keys["binding_recorded"],
        lambda: (
            {records["connection_setting"]: known.get(records["connection_setting"]), records["connection_ids"]: known[records["connection_ids"]]}
            if records["connection_ids"] in known
            else None
        ),
    )
    matches = connect.plan(sources, connections, project)
    if _binding_changed(project, matches, binding):
        result[shown["rebound"]] = _texts()["rebound"]
        rebind = refresh = True
    result.update(bind_refresh.bind_and_refresh(project, work, existing, matches, rebind, refresh, bind_empty=False))
    return result


def _incomplete(refreshed: dict, texts: dict) -> str:
    members = layout.names()["members"]
    try:
        found = json.loads(str(refreshed.get(members["refresh_error"]) or ""))
    except ValueError:
        found = {}
    code = found.get(members["error_code"]) if isinstance(found, dict) else None
    return texts["refresh_errors"].get(code, texts["refresh_incomplete"])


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
    template = settings.report_template(catalog_context.root(project), project.theme, project.report_template)
    wanted, queries = member_palette.palette_queries(project, spec, model, template)
    asks = [target.workspace_ask(found.workspace_id)] + ([runs.Ask("queries", found.arguments(), request=queries.request(), own=found.own)] if queries else [])
    answers = work.round(asks)
    members = member_palette.palette_members(wanted, answers[1]) if queries else {}
    names = layout.names()
    records, shown = names["records"], names["result"]
    built = building.build_report(project, work, model, found, target.workspace_name(answers[0]), members)
    folder = Path(built[shown["folder"]])
    _, name = pbip.identify(folder)
    digest = pbip.digest(pbip.bind_for_service(pbip.parts(folder), model_id))
    known = state.item(project, REPORT_KIND)
    pages, visuals, warnings = shown["pages"], shown["visuals"], shown["warnings"]
    summary = {pages: built[pages], visuals: built[visuals], **({warnings: built[warnings]} if built.get(warnings) else {})}
    if navigation := built.get(shown["navigation_check"]):
        summary[shown["navigation_check"]] = navigation
    unchanged = work.decide(
        names["decisions"]["report_unchanged"],
        lambda: bool(known.get(records["item_id"])) and known.get(records["workspace_id"]) == workspace and known.get(records["definition_sha256"]) == digest,
    )
    if not force and unchanged and not (replace or {}).get(REPORT_KIND):
        arguments = layout.tools()["arguments"]
        asked = {arguments["workspace"]: workspace, arguments["item"]: known.get(records["item_id"])}
        [deployed] = work.round([runs.Ask("report", asked, own=REPORT_KIND)])
        read = deployed.answer(*layout.item_place("report")) or {}
        if read.get(target.member("report_dataset")) == model_id:
            return {
                shown["report"]: name,
                shown["id"]: known.get(records["item_id"]),
                shown["skipped"]: layout.texts()["skipped"]["report"],
                **summary,
                shown["url"]: read.get(target.member("report_url")),
            }
    ask, parts, name = deploying.deploy_ask(
        work, lambda: deploying.deploy_decision(project, REPORT_KIND, workspace, replace), REPORT_KIND, workspace, folder, model_id
    )
    [deployed] = work.round([ask])
    item_id = deploying.recorded_deploy(project, work, deployed, REPORT_KIND, name, workspace, parts, model_id=model_id)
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
    records = layout.names()["records"]
    recorded, current = known.get(records["refresh_id"]), latest.get(target.member("refresh_id"))
    if isinstance(recorded, int) and isinstance(current, int):
        return current >= recorded
    recorded_request = known.get(records["refresh_request_id"])
    return bool(recorded_request) and latest.get(target.member("refresh_request")) == recorded_request


def register(command) -> None:
    named = layout.names()["stages"]
    stages = [named["model"], named["report"], named["verify"]]
    c = command("ship", exchange=True)
    c.arg(instructions.option("from"), dest="start", choices=stages, default=named["model"])
    c.arg(instructions.option("until"), choices=stages, default=named["verify"])
    c.arg(instructions.option("refresh"), action="store_true")
    c.arg(instructions.option("rebind"), action="store_true")
    c.arg(instructions.option("force"), action="store_true")
    c.replace()


def invoke(args):
    replace = replacing.replacements(args.replace)
    project = opening.open_project(args.project)
    work = target.Work(command_run.project_run(project, args), project.report_only)
    until, refresh = getattr(args, instructions.dest("until")), getattr(args, instructions.dest("refresh"))
    rebind, force = getattr(args, instructions.dest("rebind")), getattr(args, instructions.dest("force"))
    return run(project, work, args.start, until, refresh, rebind, force, replace, output.progress)
