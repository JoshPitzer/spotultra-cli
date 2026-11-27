import hashlib
import importlib.util
import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, urlencode


@lru_cache(maxsize=32)
def installed(adapter_id, expected_digest=None):
    if not isinstance(adapter_id, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", adapter_id):
        raise ValueError("Invalid release adapter ID")
    root = Path(__file__).resolve().parent / "drivers"
    path = root / (adapter_id + ".py")
    if not path.is_file() or path.resolve().parent != root:
        raise ValueError(f"Release adapter {adapter_id!r} is unavailable on this host")
    source = path.read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    if expected_digest is not None and digest != expected_digest:
        raise ValueError("Installed release adapter digest differs from the planned release")
    spec = importlib.util.spec_from_file_location(f"{__package__}.drivers.{adapter_id}", path)
    module = importlib.util.module_from_spec(spec)
    exec(compile(source, str(path), "exec"), module.__dict__)
    methods = getattr(module, "METHODS", None)
    allowed = {"http": {"GET", "POST"}, "sql_server": {"SELECT"}}.get(getattr(module, "TRANSPORT", None), set())
    if (
        getattr(module, "INTERFACE", None) != 1
        or not isinstance(methods, dict)
        or set(methods) != {"inventory", "row_count"}
        or set(methods.values()) - allowed
    ):
        raise ValueError(f"Unsupported release adapter contract for {adapter_id!r}")
    for member in ("validate", "request", "inventory", "count"):
        if not callable(getattr(module, member, None)):
            raise ValueError(f"Release adapter {adapter_id!r} lacks {member}")
    return module, digest


def identity(module, digest):
    return {
        "interface": module.INTERFACE,
        "member": f"spotultra_source_adapters/drivers/{Path(module.__file__).name}",
        "sha256": digest,
        "runtime_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "transport": module.TRANSPORT,
    }


def read_request(adapter, options, kind, identity, cursor, max_bytes):
    target = adapter.request(options, kind, identity, cursor)
    if adapter.TRANSPORT == "sql_server":
        if not isinstance(target, dict) or set(target) != {"query"} or not isinstance(target["query"], str) or not target["query"].strip():
            raise ValueError("Invalid release adapter SQL read")
        if len(target["query"].encode()) > max_bytes:
            raise ValueError("Adapter request exceeds the configured byte limit")
        return target
    if not isinstance(target, dict) or set(target) - {"path", "query", "body"}:
        raise ValueError("Invalid release adapter request")
    path = target.get("path")
    if not isinstance(path, str) or any(not re.fullmatch(r"[A-Za-z0-9_~-][A-Za-z0-9._~-]*", part) for part in path.split("/")):
        raise ValueError("Invalid adapter relative request path")
    query = target.get("query", {})
    if not isinstance(query, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in query.items()):
        raise ValueError("Invalid release adapter request")
    encoded = urlencode(query, quote_via=quote)
    result = {"path": path, "query": encoded, "method": adapter.METHODS[kind]}
    if (result["method"] == "POST") != ("body" in target):
        raise ValueError("Invalid release adapter request")
    if "body" in target:
        result["body"] = json.dumps(target["body"], separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    if len(path) + bool(encoded) + len(encoded) + len(result.get("body", "").encode()) > max_bytes:
        raise ValueError("Adapter request exceeds the configured byte limit")
    return result
