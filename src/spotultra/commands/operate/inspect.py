import json

import yaml

from ...core import naming
from ...core.project import REPORT_FILE, Project
from ...service import fabric, powerbi
from ..shared import publish, session

_MODEL_KEYS = ("name", "configuredBy", "isRefreshable", "createdDate", "targetStorageMode")
_REFRESH_KEYS = ("status", "refreshType", "startTime", "endTime")
_SCHEDULE_KEYS = ("enabled", "days", "times", "localTimeZoneId")
_REPORT_KEYS = ("id", "name", "webUrl", "deployed")


def _pick(data, keys: tuple[str, ...]):
    return {k: data[k] for k in keys if isinstance(data, dict) and data.get(k) not in (None, "", [])}


def _history(entries: list[dict]) -> list[dict]:
    out, explained = [], False
    for entry in entries:
        item = _pick(entry, _REFRESH_KEYS)
        if not explained and isinstance(entry, dict) and entry.get("serviceExceptionJson"):
            item["error"] = _error(entry["serviceExceptionJson"])
            explained = True
        out.append(item)
    return out


def _error(raw: str) -> str:
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            data = {"errorDescription": str(raw)}
        description = " ".join(str(data.get("errorDescription") or data.get("errorCode") or "").split())
        return f"{data.get('errorCode', 'error')}: {description[:100]}{'…' if len(description) > 100 else ''}"
    return ""


def run(project: Project, model: str | None = None, full: bool = False) -> dict:
    result = _inspect(project, model)
    if full:
        return result
    concise = {
        "workspace_id": result["workspace_id"],
        "model_id": result["model_id"],
        "model": _pick(result["model"], _MODEL_KEYS),
        "datasources": [{"type": d.get("datasourceType"), **(d.get("connectionDetails") or {})} for d in result["datasources"]],
        "refresh_history": _history(result["refresh_history"]),
        "refresh_schedule": {k: ", ".join(v) if isinstance(v, list) else v for k, v in _pick(result["refresh_schedule"], _SCHEDULE_KEYS).items()},
    }
    if "report" in result:
        concise["report"] = _pick(result["report"], _REPORT_KEYS)
    if "report_bound_to_intended_model" in result:
        concise["report_bound_to_intended_model"] = result["report_bound_to_intended_model"]
    return concise


def _inspect(project: Project, model: str | None = None) -> dict:
    workspace, model_id = publish.deployed(project, model)
    base = f"/groups/{workspace}/datasets/{model_id}"
    result = {
        "workspace_id": workspace,
        "model_id": model_id,
        "model": powerbi._call("GET", base).ok("read deployed model"),
        "datasources": powerbi.datasources(workspace, model_id),
        "refresh_history": powerbi._call("GET", base + "/refreshes?$top=5").ok("read refresh history").get("value", []),
        "refresh_schedule": powerbi._call("GET", base + "/refreshSchedule").ok("read refresh schedule"),
    }
    report_spec = project.path(REPORT_FILE)
    if report_spec.exists():
        default_name = naming.item("report", project.dir, project.name, project.requirement) if project.report_only else publish.load_model(project)[0].name
        report_name = (yaml.safe_load(report_spec.read_text()) or {}).get("name", default_name)
        report_workspace = fabric.workspace_id(project.workspace) if project.report_only else workspace
        report_id = fabric.find(report_workspace, "Report", report_name)
        if report_id:
            report = powerbi._call("GET", f"/groups/{report_workspace}/reports/{report_id}").ok("read deployed report")
            result["report"] = report
            result["report_bound_to_intended_model"] = report.get("datasetId") == model_id
        else:
            result["report"] = {"name": report_name, "deployed": False}
    return result


def register(command) -> None:
    c = command("inspect", model=True)
    c.arg("--full", action="store_true")


def invoke(args):
    return run(session.open_project(args.project), args.model, args.full)
