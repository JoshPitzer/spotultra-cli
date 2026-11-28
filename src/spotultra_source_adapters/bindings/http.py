import copy
import json
import re
from urllib.parse import quote, urlencode

INTERFACE = 1
SLOT = "managed_http"
SINK = "binary"
READS = {"GET", "POST"}


def connection_path(kind):
    return None


def copy_source(kind, method, templates):
    slot = copy.deepcopy(templates["http_get_slot"])
    if method == "POST":
        slot["storeSettings"].update(templates["http_post_read"])
        headers = "@concat('Content-Type: application/json', if(empty(item().headers), '', concat(decodeUriComponent('%0D%0A'), item().headers)))"
    else:
        headers = "@item().headers"
    slot["storeSettings"]["additionalHeaders"] = {"value": headers, "type": "Expression"}
    del slot["datasetSettings"]["externalReferences"]
    return slot


def encode(method, target, cursor):
    if not isinstance(target, dict) or set(target) - {"path", "query", "body", "headers"}:
        raise ValueError("Invalid release adapter request")
    path = target.get("path")
    if not isinstance(path, str) or any(not re.fullmatch(r"[A-Za-z0-9_~-][A-Za-z0-9._~-]*", part) for part in path.split("/")):
        raise ValueError("Invalid adapter relative request path")
    query = target.get("query", {})
    if not isinstance(query, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in query.items()):
        raise ValueError("Invalid release adapter request")
    encoded = urlencode(query, quote_via=quote)
    result = {"path": path, "query": encoded, "method": method}
    if (result["method"] == "POST") != ("body" in target):
        raise ValueError("Invalid release adapter request")
    if "body" in target:
        result["body"] = json.dumps(target["body"], separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    headers = target.get("headers", {})
    if not isinstance(headers, dict):
        raise ValueError("Invalid continuation header")
    lines = []
    for name, value in headers.items():
        if not isinstance(name, str) or name.lower() not in {"x-page-token", "x-next-cursor", "x-continuation-token"}:
            raise ValueError("Invalid continuation header name")
        if cursor is None or value != cursor or not re.fullmatch("[!-~][ -~]*", value):
            raise ValueError("Invalid continuation header value")
        lines.append(f"{name}: {value}")
    paging = "\r\n".join(lines)
    result["headers"] = paging
    wire = (path + ("?" + encoded if encoded else "") + paging + result.get("body", "")).encode()
    return result, wire
