from urllib import parse as protocol_url


def protocol_members(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError(message("protocol_duplicate_member"))
    return obj


def protocol_select(node, parts):
    for key in parts:
        node = node[key]
    return node


def protocol_text(value):
    if not isinstance(value, str) or not value:
        raise ValueError(message("protocol_text"))
    return value


def protocol_request(spec, request_limit, identity=None, cursor=None, parameter=None):
    parts = spec["path"].split("/")
    if "{id}" in parts:
        if not re.fullmatch(r"[A-Za-z0-9_~-][A-Za-z0-9._~-]*", identity):
            raise ValueError(message("protocol_path_id"))
        parts = [identity if part == "{id}" else part for part in parts]
    if any(not re.fullmatch(r"[A-Za-z0-9_~-][A-Za-z0-9._~-]*", part) for part in parts):
        raise ValueError(message("protocol_path"))
    query = {k: identity if v == "{id}" else v for k, v in spec.get("query", {}).items()}
    if cursor is not None:
        query[parameter] = cursor
    path, encoded = "/".join(parts), protocol_url.urlencode(query, quote_via=protocol_url.quote)
    if len(path) + bool(encoded) + len(encoded) > request_limit:
        raise ValueError(message("protocol_request_limit"))
    return path, encoded


def protocol_objects(page, spec, count):
    objects = protocol_select(page, spec["items"])
    if not isinstance(objects, list):
        raise ValueError(message("protocol_inventory_array"))
    for obj in objects:
        identity = protocol_text(protocol_select(obj, spec["id"]))
        when = count.get("when", False)
        if isinstance(when, dict):
            try:
                capability = protocol_select(obj, when["path"])
            except KeyError:
                capability = None
            when = type(capability) is type(when["equals"]) and capability == when["equals"]
        columns = {}
        if "fields" in spec:
            shape = spec["fields"]
            native = protocol_select(obj, shape["items"])
            if not isinstance(native, list):
                raise ValueError(message("protocol_field_array"))
            for field in native:
                name = protocol_text(protocol_select(field, shape["name"]))
                if name in columns:
                    raise ValueError(message("protocol_duplicate_field"))
                columns[name] = protocol_text(protocol_select(field, shape["type"]))
        yield {"id": identity, "fields": columns, "countable": when}


def protocol_adapter(src):
    if src["style"] != settings()["adapter_style"]:
        return None, None
    try:
        from spotultra_source_adapters.runtime import identity, installed
    except ImportError as error:
        raise ValueError(message("adapter_environment")) from error
    adapter, digest = installed(src["adapter"], src["adapter_digest"], src["release_identity"]["binding_sha256"])
    observed = identity(adapter, digest)
    if observed != src["release_identity"] or src["methods"] != adapter.METHODS or src["count"]["kind"] != adapter.COUNT_KIND:
        raise ValueError(message("adapter_environment"))
    adapter.validate(src["options"])
    return adapter, observed


def protocol_target(req, adapter, kind, identity=None, cursor=None):
    src, budget = req["source"]["resolved"], req["budget"]
    batch_limit = budget["batch_max_bytes"]
    request_limit = budget.get("request_bytes", batch_limit)
    if type(request_limit) is not int or request_limit < 1 or type(batch_limit) is not int or batch_limit < 1:
        raise ValueError(message("protocol_request_limit"))
    request_limit = min(request_limit, batch_limit)
    if adapter is None:
        if kind == "inventory":
            meta = src["metadata"]
            path, query = protocol_request(meta["request"], request_limit, cursor=cursor, parameter=meta.get("paging", {}).get("parameter"))
        else:
            path, query = protocol_request(src["count"]["request"], request_limit, identity)
        return {"path": path, "query": query}

    from spotultra_source_adapters.runtime import read_request

    return read_request(adapter, src["options"], kind, identity, cursor, request_limit)


def protocol_inventory(raw, src, adapter):
    if adapter is not None:
        objects, cursor = adapter.inventory(src["options"], raw)
        return objects, cursor
    page = json.loads(raw, object_pairs_hook=protocol_members)
    spec = src["metadata"]
    paging = spec.get("paging")
    cursor = None
    if paging:
        try:
            cursor = protocol_select(page, paging["cursor"])
        except KeyError:
            if not paging["missing_is_end"]:
                raise
    return protocol_objects(page, spec, src.get("count", {})), cursor


def protocol_object(obj):
    if not isinstance(obj, dict) or set(obj) != {"id", "fields", "countable"} or type(obj["countable"]) is not bool or not isinstance(obj["fields"], dict):
        raise ValueError(message("adapter_output"))
    protocol_text(obj["id"])
    for name, native_type in obj["fields"].items():
        protocol_text(name)
        protocol_text(native_type)
