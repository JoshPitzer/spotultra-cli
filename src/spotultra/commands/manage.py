import json
import re

import yaml

from ..core import naming
from ..core.project import REPORT_FILE, Project
from ..errors import ProjectError
from ..service import fabric, powerbi
from . import state, target
from .operate import _target
from .publish import load_model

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


def inspect(project: Project, model: str | None = None, full: bool = False) -> dict:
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
    workspace, model_id = _target(project, model)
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
        default_name = naming.item("report", project.dir, project.name, project.requirement) if project.report_only else load_model(project)[0].name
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


def schedule(project: Project, model: str | None, time: str, timezone: str, days: list[str]) -> dict:
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):(?:00|30)", time):
        raise ProjectError("refresh time must use HH:00 or HH:30 in the selected time zone")
    if not timezone.strip() or not days:
        raise ProjectError("refresh schedule needs a time zone and at least one day")
    target.refuse_model_commands(project, "schedule")
    workspace, model_id = _target(project, model)
    path = f"/groups/{workspace}/datasets/{model_id}/refreshSchedule"
    value = {"enabled": True, "days": list(dict.fromkeys(days)), "times": [time], "localTimeZoneId": timezone, "notifyOption": "NoNotification"}
    powerbi._call("PATCH", path, {"value": value}).ok("configure refresh schedule")
    actual = powerbi._call("GET", path).ok("read configured refresh schedule")
    return {"workspace_id": workspace, "model_id": model_id, "requested": value, "refresh_schedule": actual}


def remove_model(project: Project, model: str) -> dict:
    if not model or not model.strip():
        raise ProjectError("remove-model requires an explicit semantic model name or id")
    target.refuse_model_commands(project, "remove-model")
    workspace, model_id = _target(project, model)
    powerbi.delete_model(workspace, model_id)
    forgotten = state.forget(project, workspace, model_id)
    return {"workspace_id": workspace, "model_id": model_id, "requested_model": model, "deleted": True, **({"forgotten": forgotten} if forgotten else {})}
