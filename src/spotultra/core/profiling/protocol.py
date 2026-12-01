import re
from urllib.parse import quote, urlencode

from spotultra_source_adapters.runtime import installed


def release(source: dict) -> tuple:
    required = {"name", "description", "style", "sink", "adapter", "options", "access", "projection"}
    if set(source) != required or not isinstance(source["options"], dict) or not isinstance(source["adapter"], str):
        raise ValueError("release adapter definition")
    if any(not isinstance(source[key], str) or not source[key].strip() for key in ("access", "projection")):
        raise ValueError("release adapter access and projection")
    adapter, digest = installed(source["adapter"])
    adapter.validate(source["options"])
    if getattr(adapter, "COUNT_KIND", None) not in ("measured", "estimated", "declared"):
        raise ValueError("release adapter count kind")
    return adapter, digest


def validate(source: dict, request_limit: int | None) -> None:
    def require(test, field):
        if not test:
            raise ValueError(field)

    def fields(obj, required, optional=()):
        require(isinstance(obj, dict) and set(required) <= obj.keys() <= set(required) | set(optional), ", ".join(required))

    def pointer(value):
        require(isinstance(value, list) and all(isinstance(k, str) and k for k in value), "JSON field path")

    def request(spec, bindings):
        fields(spec, ["path"], ["query"])
        path = spec["path"]
        require(isinstance(path, str) and (request_limit is None or len(path) <= request_limit), "request path")
        for part in path.split("/"):
            require((part == "{id}" and "id" in bindings) or re.fullmatch(r"[A-Za-z0-9_~-][A-Za-z0-9._~-]*", part), "relative path segment")
        query = spec.get("query", {})
        require(isinstance(query, dict), "request query")
        for key, value in query.items():
            require(isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_.~-]+", key), "query parameter name")
            require(isinstance(value, str) and (not any(c in value for c in "{}") or value in bindings.values()), "query parameter value")

        base = path.replace("{id}", "x")
        encoded = urlencode({k: "x" if v == "{id}" else v for k, v in query.items()}, quote_via=quote)
        require(request_limit is None or len(base) + bool(encoded) + len(encoded) <= request_limit, "request size")

    fields(source, ["name", "description", "style", "sink", "metadata", "projection", "access"], ["count"])
    for key in ("projection", "access"):
        require(isinstance(source[key], str) and bool(source[key].strip()), key)
    meta = source["metadata"]
    fields(meta, ["request", "items", "id"], ["paging", "fields"])
    request(meta["request"], {})
    pointer(meta["items"])
    pointer(meta["id"])
    if "paging" in meta:
        paging = meta["paging"]
        fields(paging, ["cursor", "parameter", "missing_is_end"])
        pointer(paging["cursor"])
        require(bool(paging["cursor"]) and type(paging["missing_is_end"]) is bool, "paging")
        param = paging["parameter"]
        require(isinstance(param, str) and re.fullmatch(r"[A-Za-z0-9_.~-]+", param) and param not in meta["request"].get("query", {}), "paging parameter")
    if "fields" in meta:
        fields(meta["fields"], ["items", "name", "type"])
        for value in meta["fields"].values():
            pointer(value)
    if "count" in source:
        count = source["count"]
        fields(count, ["request", "value", "when", "kind"])
        request(count["request"], {"id": "{id}"})
        require("{id}" in count["request"]["path"].split("/") or "{id}" in count["request"].get("query", {}).values(), "object-specific count request")
        pointer(count["value"])
        when = count["when"]
        if type(when) is not bool:
            fields(when, ["path", "equals"])
            pointer(when["path"])
            require(type(when["equals"]) in (str, bool, int), "capability equality")
        require(count["kind"] in ("measured", "declared", "estimated"), "count kind")
