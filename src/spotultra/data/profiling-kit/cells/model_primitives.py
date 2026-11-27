def object_key(schema, name):
    rule = settings()["object_name"]
    escape, separator = rule["escape"], rule["separator"]
    parts = (schema, name) if schema else (name,)
    return separator.join(part.replace(escape, escape + escape).replace(separator, escape + separator) for part in parts)


def new_model():
    return {"objects": {}, "foreign_keys": [], "statistics": {}, "frequent": {}, "kinds": [], "aggregation": {"all": False, "sets": []}}


def new_object(schema, name, object_type, is_view):
    return {
        "key": object_key(schema, name),
        "schema": schema,
        "name": name,
        "type": object_type,
        "is_view": is_view,
        "row_count": None,
        "bytes": None,
        "cdc_enabled": None,
        "change_tracking": None,
        "security_policy": None,
        "partition_scheme": None,
        "columns": [],
        "keys": [],
        "indexes": [],
    }


def new_column(name, ordinal, data_type, rules):
    return {
        "name": name,
        "ordinal": ordinal,
        "data_type": data_type,
        "type_class": type_class(data_type, rules),
        "max_length": None,
        "precision": None,
        "scale": None,
        "nullable": None,
        "collation": None,
        "is_identity": None,
        "is_computed": None,
    }
