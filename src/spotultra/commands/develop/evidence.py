import json
from datetime import datetime, timezone
from pathlib import Path

import yaml

from ... import config, datafiles
from ...core import naming
from ...core.catalog.layout import REPORT_KIND
from ...core.project import REPORT_FILE, Project
from ...exchange import layout, runs
from ..shared import connect, state, target
from ..shared.session import command_run, opening, run_log

_MODEL_KEYS = tuple(layout.names()["members"]["model_evidence"])
_REFRESH_KEYS = tuple(layout.names()["members"]["refresh_evidence"])
_SCHEDULE_KEYS = tuple(layout.names()["members"]["schedule_evidence"])
_REPORT_KEYS = tuple(layout.names()["members"]["report_evidence"])


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["evidence"]


def gather(project: Project, work: target.Work) -> dict:
    names = layout.names()
    records, evidence = names["records"], names["evidence"]
    arguments = layout.tools()["arguments"]
    found = target.resolve(project)
    report = state.item(project, REPORT_KIND) if project.report_only else {}
    asks = [runs.Ask(role, found.arguments(), own=found.own) for role in ("model", "data_sources", "history", "schedule")]
    if not project.report_only:
        asks.append(runs.Ask("connections"))
    elif report.get(records["item_id"]):
        asks.append(
            runs.Ask(
                "report",
                {arguments["workspace"]: report.get(records["workspace_id"]) or project.workspace, arguments["item"]: report[records["item_id"]]},
                own=REPORT_KIND,
            )
        )
    work.labelled = True
    answers = work.round(asks)
    filed = _lasting(answers[0].subject, [found.model_id, report.get(records["item_id"])])
    model = answers[0].answer(*layout.item_place("model")) or {}
    work.label = str(model.get(target.member("model_name")) or "") or None
    inspected = {
        records["workspace_id"]: found.workspace_id,
        records["model_id"]: found.model_id,
        evidence["model"]: _pick(model, _MODEL_KEYS),
        evidence["datasources"]: _datasources(answers[1]),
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
            default_name = naming.item(REPORT_KIND, project.dir, project.name, project.requirement)
            spec = yaml.safe_load(project.path(REPORT_FILE).read_text()) or {}
            inspected[evidence["report"]] = {
                evidence["name"]: spec.get(config.data(*datafiles.PROJECT_SPEC_KEYS)[REPORT_FILE]["name"], default_name),
                evidence["deployed"]: False,
            }
        binding = _referenced(project)
    else:
        binding = [vars(m) for m in connect.plan(answers[1], answers[4], project)]
    return {"inspected": inspected, "binding": binding, "answers": filed}


def _lasting(subject: layout.Subject, items: list) -> dict:
    names = layout.names()
    separator, places = str(names["answer"]["separator"]), [layout.item_place(name) for name in names["evidence"]["answer_places"]]
    found = {}
    for item in filter(None, items):
        folder = subject.downloads / str(item)
        kept = [separator.join(place) for place in places if folder.joinpath(*place).exists()]
        if kept:
            found[str(folder)] = kept
    return found


def _datasources(answer) -> list[dict] | dict:
    names = layout.names()
    members, evidence, filed = names["members"], names["evidence"], names["answer"]
    found = answer.document(*layout.item_place("data_sources"))
    if filed["error"] in found:
        return {evidence["error"]: str(found[filed["error"]])}
    return [{evidence["type"]: d.get(members["datasource_type"]), **(d.get(members["connection_details"]) or {})} for d in found.get(filed["answer"]) or []]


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
        description = _texts()["space"].join(str(data.get(described) or data.get(coded) or "").split())
        more = texts["more"] if len(description) > limit else ""
        return texts["error"].format(code=data.get(coded, texts["no_code"]), description=description[:limit], more=more)
    return ""


def run(project: Project, work: target.Work, ship_result: dict | None = None, gathered: dict | None = None) -> dict:
    names, texts = layout.names(), _texts()
    laid = names["evidence"]
    gathered = gathered or gather(project, work)
    inspected, binding = gathered["inspected"], gathered["binding"]
    folder = project.work / laid["folder"]
    folder.mkdir(parents=True, exist_ok=True)
    verify_name = names["verify"]["file"]
    verify_file = project.work / verify_name
    verified = json.loads(verify_file.read_text()) if verify_file.exists() else None
    files = {laid["inspect"]: inspected, laid["binding"]: binding, names["records"]["file"]: state.read(project)}
    if verified is not None:
        files[verify_name] = verified
    for name, data in files.items():
        (folder / name).write_text(json.dumps(data, indent=names["output"]["json_indent"], default=str) + "\n")
    if ship_result is not None:
        files[laid["ship"]] = save_ship(folder, ship_result)
    kept = [texts["kept"].format(file=laid["ship"])] if ship_result is None and (folder / laid["ship"]).exists() else []
    now = datetime.now(timezone.utc)
    started = run_log.current_start()
    elapsed = (now - config.parse(started)).total_seconds() if started else None
    stages = (ship_result or {}).get(names["result"]["stages"])
    runs_logged = run_log.run_log(project, config.stamp(now), elapsed, stages)
    readme = laid["readme"]
    (folder / readme).write_text(_readme(project, inspected, binding, verified, runs_logged))
    result = names["result"]
    written = [str(folder / name) for name in sorted([*files, readme])]
    return {result["evidence"]: str(folder), result["files"]: written + kept, result["answer_files"]: gathered.get("answers") or {}}


def _referenced(project: Project) -> dict:
    keys = layout.names()["binding_record"]
    return {
        keys["referenced_model"]: project.model,
        keys["model_workspace"]: project.model_workspace or project.workspace,
        keys["managed_here"]: False,
        keys["note"]: _texts()["referenced_note"],
    }


def save_ship(folder: str | Path, ship_result: dict) -> dict:
    names = layout.names()
    (Path(folder) / names["evidence"]["ship"]).write_text(json.dumps(ship_result, indent=names["output"]["json_indent"], default=str) + "\n")
    return ship_result


def _readme(project: Project, inspected: dict, binding, verified: dict | None, runs: list[dict]) -> str:
    texts, names = _texts(), layout.names()
    records, members, evidence, bound, checked, log = (
        names["records"],
        names["members"],
        names["evidence"],
        names["binding_record"],
        names["verify"],
        names["run_log"],
    )
    lines = [texts["title"].format(name=project.name), "", texts["deployed"], ""]
    lines.append(texts["workspace"].format(workspace=inspected[records["workspace_id"]]))
    lines.append(texts["model"].format(model=inspected[records["model_id"]], name=inspected[evidence["model"]].get(members["model_name"], "")))
    report = inspected.get(evidence["report"]) or {}
    if report.get(members["report_id"]):
        lines.append(
            texts["report"].format(
                report=report[members["report_id"]],
                name=report.get(members["report_name"], ""),
                bound=inspected.get(evidence["report_bound_to_intended_model"]),
            )
        )
        if report.get(members["report_url"]):
            lines.append(texts["report_url"].format(url=report[members["report_url"]]))
    refreshes = inspected.get(evidence["refresh_history"]) or []
    if refreshes:
        last = next((r for r in refreshes if r.get(members["refresh_type"]) in members["refresh_types"]), next(iter(refreshes)))
        lines.append(
            texts["last_refresh"].format(
                status=last.get(members["refresh_status"]), start=last.get(members["refresh_start"], ""), end=last.get(members["refresh_end"], "")
            )
        )
    _binding_lines(lines, texts, project, bound, binding)
    _verification_lines(lines, texts, project, verified, checked)
    _run_lines(lines, texts, runs, log, names)
    return "\n".join(lines) + "\n"


def _binding_lines(lines, texts, project, bound, binding) -> None:
    if project.report_only:
        lines.append(texts["referenced"].format(workspace=project.model_workspace or project.workspace, model=project.model))
    else:
        lines.append(texts["workflow"].format(note=texts["workflow_notes"][project.workflow]))
        lines += ["", texts["binding"], "", texts["binding_table"]]
        lines += [
            texts["binding_row"].format(
                type=b.get(bound["type"]),
                path=b.get(bound["path"]),
                connection=b.get(bound["connection_name"]) or b.get(bound["connection_id"]) or b.get(bound["reason"]),
                connectivity=b.get(bound["connectivity"]),
            )
            for b in binding
        ]


def _verification_lines(lines, texts, project, verified, checked) -> None:
    if verified is not None:
        checks = verified.get(checked["checks"]) or []
        failed = [c for c in checks if c.get(checked["status"]) != checked["pass_status"]]
        visuals = verified.get(checked["visuals"]) or {}
        lines += ["", texts["verification"], ""]
        if not project.report_only:
            lines.append(texts["measures"].format(measures=verified.get(checked["measures"]), errors=len(verified.get(checked["measure_errors"]) or {})))
            lines.append(texts["column_errors"].format(errors=len(verified.get(checked["column_errors"]) or {})))
        lines.append(texts["checks"].format(passed=len(checks) - len(failed), failed=len(failed)))
        lines += [
            texts["failed_check"]
            .format(
                name=c[checked["name"]],
                status=c.get(checked["status"]),
                got=c.get(checked["got"]),
                expect=c.get(checked["expect"]),
                detail=c.get(checked["detail"], ""),
            )
            .rstrip()
            for c in failed
        ]
        if visuals:
            lines.append(
                texts["visuals"].format(
                    ok=visuals.get(checked["ok"], 0), empty=len(visuals.get(checked["empty"]) or []), errors=len(visuals.get(checked["errors"]) or [])
                )
            )


def _run_lines(lines, texts, runs, log, names) -> None:
    if runs:
        lines += ["", texts["elapsed"], "", texts["runs_table"]]
        lines += [
            texts["run_row"].format(
                command=_cell(_argv(r)), start=r[log["start"]], end=r[log["end"]], seconds=round(r[log["seconds"]], 1), outcome=_cell(r[log["outcome"]])
            )
            for r in runs
        ]
        total = (max(config.parse(r[log["end"]]) for r in runs) - min(config.parse(r[log["start"]]) for r in runs)).total_seconds()
        lines += ["", texts["wall_time"].format(total=round(total), inside=round(sum(r[log["seconds"]] for r in runs)))]
        lines.append(texts["tokens"])
        shipped = next((r for r in reversed(runs) if r.get(log["stages"])), None)
        if shipped:
            shipped = {**shipped, log["seconds"]: _spent(runs, shipped)}
            outside = max(shipped[log["seconds"]] - sum(shipped[log["stages"]].values()), 0.0)
            lines += ["", texts["stages"].format(command=_cell(_argv(shipped)), start=shipped[log["start"]]), "", texts["stages_table"]]
            lines += [texts["stage_row"].format(name=_cell(name), seconds=seconds) for name, seconds in shipped[log["stages"]].items()]
            lines += [texts["outside_stages"].format(seconds=outside), texts["total"].format(seconds=shipped[log["seconds"]])]
            if names["stages"]["evidence"] not in shipped[log["stages"]]:
                lines += ["", texts["evidence_stage"]]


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
    log, limit, more = layout.names()["run_log"], int(layout.names()["limits"]["evidence_argv_chars"]), layout.texts()["evidence"]["more"]
    text = _texts()["space"].join(run.get(log["argv"]) or [run[log["command"]]])
    return text if len(text) <= limit else text[: limit - len(more)] + more


def _cell(text) -> str:
    texts = _texts()
    return texts["space"].join(str(text).split()).replace(texts["cell_pipe"], texts["cell_pipe_escaped"])


def register(command) -> None:
    command("evidence", exchange=True)


def invoke(args):
    project = opening.open_project(args.project)
    return run(project, target.Work(command_run.project_run(project, args), project.report_only))
