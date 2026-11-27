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
    if not isinstance(value, str) or not value or len(value.encode()) > settings()["protocol_limits"]["text_bytes"]:
        raise ValueError(message("protocol_text"))
    return value


def protocol_request(spec, identity=None, cursor=None, parameter=None):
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
    if len(path) + bool(encoded) + len(encoded) > settings()["protocol_limits"]["request_bytes"]:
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
