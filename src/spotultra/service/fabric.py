import re

from .. import config
from ..errors import ServiceError
from .http import operation_result, request, wait_operation


def _api() -> str:
    return config.get("cloud", "fabric_api")


_SEGMENT = {"SemanticModel": "semanticModels", "Report": "reports"}
_GUID = re.compile(r"[0-9a-fA-F-]{36}")
MY_WORKSPACE = "My Workspace"
_PERSONAL_NAMES = {"my workspace", "me"}
_personal: dict = {}


def workspaces() -> list[dict]:
    return request("GET", f"{_api()}/workspaces").ok("list workspaces").get("value", [])


def workspace_id(workspace: str) -> str:
    if _GUID.fullmatch(workspace or ""):
        return workspace
    listed = workspaces()
    if (workspace or "").strip().lower() in _PERSONAL_NAMES:
        return personal_workspace_id(listed)
    for w in listed:
        if w["displayName"] == workspace:
            return w["id"]
    raise ServiceError(f"workspace not found: {workspace}")


def personal_workspace_id(listed: list[dict] | None = None) -> str:
    tenant = config.get("tenant", "id")
    if tenant not in _personal:
        personal = next((w for w in (listed if listed is not None else workspaces()) if w.get("type") == "Personal"), None)
        if personal is None:
            raise ServiceError("no personal workspace (My Workspace) is visible to this sign-in")
        _personal[tenant] = personal["id"]
    return _personal[tenant]


def is_personal(workspace_id: str) -> bool:
    try:
        return workspace_id == personal_workspace_id()
    except ServiceError:
        return False


def items(workspace: str, item_type: str | None = None) -> list[dict]:
    query = f"?type={item_type}" if item_type else ""
    return request("GET", f"{_api()}/workspaces/{workspace}/items{query}").ok("list items").get("value", [])


def find(workspace: str, item_type: str, name_or_id: str) -> str | None:
    if _GUID.fullmatch(name_or_id):
        return name_or_id
    return next((i["id"] for i in items(workspace, item_type) if i["displayName"] == name_or_id), None)


def deploy(workspace: str, item_type: str, name: str, parts: list[dict], existing: str | None) -> dict:
    segment = _SEGMENT[item_type]
    definition = {"definition": {"parts": parts}}
    if existing:
        response = request("POST", f"{_api()}/workspaces/{workspace}/{segment}/{existing}/updateDefinition", definition)
    else:
        response = request("POST", f"{_api()}/workspaces/{workspace}/{segment}", {"displayName": name, **definition})
    if response.status == 202:
        wait_operation(response, f"{item_type} '{name}'")
    else:
        response.ok(f"deploy {item_type} '{name}'")
    return {"type": item_type, "name": name, "id": existing or find(workspace, item_type, name), "created": existing is None}


def definition(workspace: str, item_type: str, item_id: str, definition_format: str | None = None) -> dict:
    query = f"?format={definition_format}" if definition_format else ""
    response = request("POST", f"{_api()}/workspaces/{workspace}/{_SEGMENT[item_type]}/{item_id}/getDefinition{query}")
    return operation_result(response, f"read {item_type} definition")["definition"]


def workspace_name(workspace: str) -> str:
    return request("GET", f"{_api()}/workspaces/{workspace}").ok("read workspace").get("displayName", "")


def connections() -> list[dict]:
    return list(iter_connections())


def iter_connections():
    url = f"{_api()}/connections"
    while url:
        body = request("GET", url).ok("list connections")
        yield from body.get("value", [])
        url = body.get("continuationUri")


def bind_connection(workspace: str, model: str, connection_id: str, connectivity: str, source_type: str, path: str) -> None:
    binding = {"id": connection_id, "connectivityType": connectivity, "connectionDetails": {"type": source_type, "path": path}}
    request("POST", f"{_api()}/workspaces/{workspace}/semanticModels/{model}/bindConnection", {"connectionBinding": binding}).ok("bind connection")
