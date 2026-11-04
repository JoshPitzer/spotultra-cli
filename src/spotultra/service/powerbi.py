import json
import re
import time
import urllib.parse

from .. import config
from ..errors import ServiceError
from . import auth, fabric
from .http import multipart, polls, request


def _call(method: str, path: str, body: object = None, retry: bool = True, content_type: str = "application/json", retry_status: set[int] | None = None):
    return request(method, config.get("cloud", "powerbi_api") + path, body, auth.resource("powerbi"), retry, content_type, retry_status)


def _scope(workspace: str) -> str:
    return "" if fabric.is_personal(workspace) else f"/groups/{workspace}"


def _portal_group(workspace: str) -> str:
    return f"{config.get('cloud', 'powerbi_portal')}/groups/{'me' if fabric.is_personal(workspace) else workspace}"


def _tenant() -> str:
    return f"?ctid={config.get('registration', 'tenant_id')}"


def report_url(workspace: str, report: str) -> str:
    return f"{_portal_group(workspace)}/reports/{report}{_tenant()}"


def workspace_url(workspace: str) -> str:
    return f"{_portal_group(workspace)}/list{_tenant()}"


def datasources(workspace: str, model: str) -> list[dict]:
    return _call("GET", f"{_scope(workspace)}/datasets/{model}/datasources").ok("list data sources").get("value", [])


def refresh(workspace: str, model: str, timeout: int = 3600) -> dict:
    before = latest_refresh(workspace, model) or {}
    response = _call("POST", f"{_scope(workspace)}/datasets/{model}/refreshes", {"notifyOption": "NoNotification"}, retry=False)
    if response.status == 429:
        raise ServiceError("Power BI refused another refresh of this model now; shared (Pro) capacity allows 8 refreshes per model per day")
    response.ok("start refresh")
    headers = {k.lower(): v for k, v in (response.headers or {}).items()}
    request_id = headers.get("requestid") or headers.get("x-ms-request-id")
    return wait_refresh(workspace, model, timeout, request_id=request_id, after=before.get("id"), known=bool(before))


def wait_refresh(workspace: str, model: str, timeout: int = 3600, request_id: str | None = None, after: int | None = None, known: bool = False) -> dict:
    started = time.time()
    while time.time() - started < timeout:
        time.sleep(6)
        latest = (_own(refreshes(workspace, model, 5), request_id, after) if request_id or known else latest_refresh(workspace, model)) or {}
        if latest.get("status") not in (None, "Unknown"):
            result = {"status": latest["status"], "seconds": round(time.time() - started), "id": latest.get("id"), "requestId": latest.get("requestId")}
            if latest["status"] != "Completed":
                result["error"] = _refresh_error(latest.get("serviceExceptionJson", ""))
            return result
    return {"status": "Timeout", "seconds": timeout}


def refreshes(workspace: str, model: str, top: int = 1) -> list[dict]:
    return _call("GET", f"{_scope(workspace)}/datasets/{model}/refreshes?$top={top}").ok("refresh status").get("value", [])


def latest_refresh(workspace: str, model: str) -> dict | None:
    found = refreshes(workspace, model, 1)
    return found[0] if found else None


def _own(entries: list[dict], request_id: str | None, after: int | None) -> dict | None:
    if request_id:
        match = next((e for e in entries if str(e.get("requestId") or "").lower() == request_id.lower()), None)
        if match:
            return match
    newer = [e for e in entries if isinstance(e.get("id"), int) and (after is None or e["id"] > after)]
    return min(newer, key=lambda e: e["id"]) if newer else None


def import_file(workspace: str, name: str, data: bytes, timeout: int = 900) -> dict:
    body, content_type = multipart("file", f"{name}.pbix", data)
    query = urllib.parse.urlencode({"datasetDisplayName": name, "nameConflict": "GenerateUniqueName"})
    started = _call("POST", f"{_scope(workspace)}/imports?{query}", body, content_type=content_type, retry_status={429}).ok(f"import '{name}'")
    return wait_import(workspace, started["id"], name, timeout)


def wait_import(workspace: str, import_id: str, name: str, timeout: int = 900) -> dict:
    started, delays = time.time(), polls(10)
    while time.time() - started < timeout:
        time.sleep(next(delays))
        state = _call("GET", f"{_scope(workspace)}/imports/{import_id}").ok(f"import status of '{name}'")
        if state.get("importState") == "Succeeded":
            return state
        if state.get("importState") == "Failed":
            raise ServiceError(f"import '{name}' failed: {json.dumps(state.get('error') or state)[:600]}")
    raise ServiceError(f"import '{name}' did not finish within {timeout} seconds (import id {import_id})")


def delete_report(workspace: str, report_id: str) -> None:
    _call("DELETE", f"{_scope(workspace)}/reports/{report_id}").ok("delete report")


def delete_model(workspace: str, model_id: str) -> None:
    _call("DELETE", f"{_scope(workspace)}/datasets/{model_id}").ok("delete semantic model")


def report(workspace: str, report_id: str) -> dict:
    return _call("GET", f"{_scope(workspace)}/reports/{report_id}").ok("read deployed report")


def execute_dax(workspace: str, model: str, query: str) -> list[dict]:
    body = {"queries": [{"query": query}], "serializerSettings": {"includeNulls": True}}
    r = _call("POST", f"{_scope(workspace)}/datasets/{model}/executeQueries", body)
    if r.status != 200:
        raise ServiceError(_dax_error(r.body))
    result = r.body["results"][0]
    if "error" in result:
        raise ServiceError(_dax_error(result))
    rows = (result.get("tables") or [{"rows": []}])[0]["rows"]
    return [{re.sub(r"^.*\[(.*)\]$", r"\1", k): v for k, v in row.items()} for row in rows]


def _refresh_error(raw: str) -> str:
    try:
        data = json.loads(raw)
    except ValueError:
        return raw[:800]
    if data.get("errorCode") == "ModelRefreshFailed_CredentialsNotSpecified":
        return "the data source has no credentials: it is not bound to an existing connection (see `spotultra connections`)"
    return json.dumps(data)[:800]


def _dax_error(body: object) -> str:
    text = body if isinstance(body, str) else json.dumps(body)
    values = re.findall(r'"value":\s*"((?:[^"\\]|\\.)*)"', text)
    message = next((v for v in values if not v.isdigit()), text[:600])
    return re.sub(r"</?oii>", "", message)[:600]
