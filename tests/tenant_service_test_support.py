import base64
import json
import uuid
from pathlib import Path

from spotultra.core.kit import request as kit_request


def payload_files(source: Path | None) -> list[tuple[str, bytes]]:
    if source is None:
        return []
    listed = json.loads((source / "parts.json").read_text())["parts"]
    return sorted((entry["path"], (source / entry["file"]).read_bytes()) for entry in listed)


def prepare_deployment(tenant, arguments: dict, work) -> None:
    source = work / "payload" / arguments["payload"] if "payload" in arguments else None
    parts = [
        {"path": path, "payload": base64.b64encode(data).decode(), "payloadType": "InlineBase64"} for path, data in payload_files(source)
    ]
    tenant.sent.append((arguments["type"], arguments["display_name"], parts))


def workspaces(tenant, tool: str, arguments: dict, folder, work, run_id: str) -> dict:
    values = {}
    if tool == "read_workspace":
        tenant._file(folder, ("properties.json",), run_id, tenant.workspace)

    elif tool == "find_workspaces":
        values = {"matches": [w for w in tenant.workspaces if w["name"].casefold() == arguments["display_name"].casefold()]}

    elif tool == "list_capacities":
        values = {"capacities": tenant.capacities}

    elif tool == "create_workspace":
        values = {"id": str(uuid.uuid4()), "name": arguments["display_name"], "created": True}
        tenant.workspaces.append({"id": values["id"], "name": values["name"], "capacity": arguments.get("capacity")})

    return values


def connections(tenant, tool: str, arguments: dict, folder, work, run_id: str) -> dict:
    values = {}
    if tool == "read_connections":
        tenant._file(folder, ("list.json",), run_id, tenant.connections)

    elif tool == "read_data_sources":
        tenant._file(folder, ("data-sources", "list.json"), run_id, tenant.data_sources)
        tenant._file(folder, ("data-sources", "connections.json"), run_id, tenant.item_connections)

    elif tool == "bind_connections":
        tenant.bindings = arguments["bindings"]
        tenant._file(folder, ("data-sources", "bindings.json"), run_id, {"bindings": arguments["bindings"]})

    return values


def models(tenant, tool: str, arguments: dict, folder, work, run_id: str) -> dict:
    values = {}
    if tool == "read_model_shape":
        for key, rows in tenant.shape.items():
            tenant._file(folder, ("queries", "shape", f"{key}.json"), run_id, rows, seconds=0.1)

    elif tool == "read_model":
        tenant._file(folder, ("model", "properties.json"), run_id, tenant.model)

    elif tool == "read_report":
        tenant._file(folder, ("report", "properties.json"), run_id, tenant.report)

    elif tool == "create_shortcut":
        tenant.shortcuts.append(arguments)
        values = {"path": arguments["path"], "name": arguments["name"]}

    return values


def queries(tenant, tool: str, arguments: dict, folder, work, run_id: str) -> dict:
    values = {}
    if tool == "run_queries":
        for entry in arguments["queries"]:
            failed = _query(tenant, folder, entry, run_id)
            if failed:
                for fallback in entry.get("fallback") or []:
                    _query(tenant, folder, fallback, run_id)

    return values


def deployment(tenant, tool: str, arguments: dict, folder, work, run_id: str) -> dict:
    values = {}
    if tool == "deploy_item":
        item = arguments.get("item") or tenant.items.get(arguments["display_name"]) or str(uuid.uuid4())
        tenant.items[arguments["display_name"]] = item
        values = {"item_id": item, "created": not arguments.get("item")}
        if arguments["type"] == "Report":
            values["url"] = tenant.report["webUrl"]
        tenant._file(folder, ("deploy", "status.json"), run_id, {**values, "type": arguments["type"]})

    return values


def refresh(tenant, tool: str, arguments: dict, folder, work, run_id: str) -> dict:
    values = {}
    if tool == "refresh_model":
        tenant.refreshes += 1
        made = {"status": tenant.refresh_status, "id": 100 + tenant.refreshes, "requestId": f"req-{tenant.refreshes}", "error": tenant.refresh_error}
        tenant.history.insert(0, made)
        tenant._file(folder, ("refresh", "runs", f"{made['id']}.json"), run_id, made)
        values = {"status": made["status"]}

    elif tool == "read_refresh_history":
        tenant._file(folder, ("refresh", "history.json"), run_id, tenant.history)

    elif tool == "read_refresh_schedule":
        tenant._file(folder, ("refresh", "schedule.json"), run_id, tenant.schedule)

    return values


def onelake(tenant, tool: str, arguments: dict, folder, work, run_id: str) -> dict:
    values = {}
    if tool == "write_onelake_file":
        [(_, data)] = payload_files(work / "payload" / arguments["payload"])
        tenant.onelake[arguments["path"]] = data.decode()
        values = {"path": arguments["path"]}

    elif tool == "read_onelake_file":
        tenant._file(folder, ("files", "read.json"), run_id, json.loads(tenant.onelake[arguments["path"]]))
        values = {"path": arguments["path"]}

    return values


def jobs(tenant, tool: str, arguments: dict, folder, work, run_id: str) -> dict:
    values = {}
    if tool == "run_item_job":
        tenant.jobs.append(arguments)
        given = next(iter(arguments["parameters"].values()))
        if arguments.get("exclusive") and tenant.running:
            path, held = tenant.running.pop(0)(arguments)
            if held is not None:
                tenant.onelake[path] = json.dumps(held)
            values = {"status": "Completed", "job": str(uuid.uuid4()), "adopted": True}
            tenant._file(folder, ("jobs", "instance.json"), run_id, values)
            return values
        request = json.loads(next(text for path, text in tenant.onelake.items() if given.endswith(path)))
        result = tenant.kit(request)
        if "source" in request:
            result = {**result, "request_file": given}
        tenant.onelake[kit_request.result_file(request["run_id"])] = json.dumps(result)
        values = {"status": "Completed", "job": str(uuid.uuid4())}
        tenant._file(folder, ("jobs", "instance.json"), run_id, values)

    return values


def _query(tenant, folder: dict, entry: dict, run_id: str) -> bool:
    try:
        rows = tenant.query(entry["query"])
    except Exception as error:
        tenant._file(folder, ("queries", *entry["file"].split("/")), run_id, error=str(error), seconds=0.1, error_code=getattr(error, "error_code", None))
        return True
    tenant._file(folder, ("queries", *entry["file"].split("/")), run_id, rows, seconds=0.1)
    return False


HANDLERS = {
    "read_workspace": workspaces,
    "find_workspaces": workspaces,
    "list_capacities": workspaces,
    "create_workspace": workspaces,
    "read_connections": connections,
    "read_data_sources": connections,
    "bind_connections": connections,
    "read_model_shape": models,
    "read_model": models,
    "read_report": models,
    "create_shortcut": models,
    "run_queries": queries,
    "deploy_item": deployment,
    "refresh_model": refresh,
    "read_refresh_history": refresh,
    "read_refresh_schedule": refresh,
    "write_onelake_file": onelake,
    "read_onelake_file": onelake,
    "run_item_job": jobs,
}
