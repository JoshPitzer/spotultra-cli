from .... import config
from ....core.project import Project
from ....exchange import layout
from . import messages


def readme(project: Project, inspected: dict, binding, verified: dict | None, runs: list[dict]) -> str:
    texts, names = messages.texts(), layout.names()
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
    text = messages.texts()["space"].join(run.get(log["argv"]) or [run[log["command"]]])
    return text if len(text) <= limit else text[: limit - len(more)] + more


def _cell(text) -> str:
    texts = messages.texts()
    return texts["space"].join(str(text).split()).replace(texts["cell_pipe"], texts["cell_pipe_escaped"])
