import xml.etree.ElementTree as ElementTree


def answer_rows(rows, kind):
    cols = kit_data("answers")["kinds"][kind]
    out = []
    for r in rows or []:
        low = {str(k).lower(): v for k, v in r.items()}
        out.append({c: low.get(c) for c in cols})
    return out


def object_key(schema, name):
    rule = settings()["object_name"]
    return fill(rule["with_schema"] if schema else rule["without_schema"], {"schema": schema, "name": name})


def new_model():
    return {"objects": {}, "foreign_keys": [], "statistics": {}, "frequent": {}, "facts": [], "kinds": [], "aggregation": {"all": False, "sets": []}}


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


def row_object(m, r, schema_field="schema_name", table_field="table_name"):
    return m["objects"].get(object_key(r[schema_field] or "", r[table_field]))


def by_ordinal(rows):
    return sorted(rows, key=lambda r: as_int(r["ordinal"]) or 0)


def grouped(rows, key):
    out = {}
    for r in rows:
        out.setdefault(key(r), []).append(r)
    return out


def model_tables(m, rows, src):
    views = kit_data("answers")["view_types"]
    for r in answer_rows(rows, "tables"):
        ttype = str(r["table_type"] or "").upper()
        o = new_object(r["schema_name"] or "", r["table_name"], ttype, ttype in views)
        if not o["is_view"]:
            o["row_count"], o["bytes"] = as_int(r["row_count"]), as_int(r["bytes"])
        o.update(
            cdc_enabled=as_bool(r["cdc_enabled"]),
            change_tracking=as_bool(r["change_tracking"]),
            security_policy=as_bool(r["security_policy"]),
            partition_scheme=r["partition_scheme"],
        )
        m["objects"][o["key"]] = o


def model_columns(m, rows, src):
    for r in by_ordinal(answer_rows(rows, "columns")):
        o = row_object(m, r)
        if o is None:
            continue
        c = new_column(r["column_name"], as_int(r["ordinal"]), r["data_type"], src["type_classes"])
        c.update(
            max_length=as_int(r["max_length"]),
            precision=as_int(r["numeric_precision"]),
            scale=as_int(r["numeric_scale"]),
            nullable=as_bool(r["nullable"]),
            collation=r["collation"],
            is_identity=as_bool(r["is_identity"]),
            is_computed=as_bool(r["is_computed"]),
        )
        o["columns"].append(c)


def model_keys(m, rows, src):
    rows = answer_rows(rows, "keys")
    for (okey, name), rs in grouped(rows, lambda r: (object_key(r["schema_name"] or "", r["table_name"]), r["constraint_name"])).items():
        o = m["objects"].get(okey)
        if o is not None:
            o["keys"].append({"name": name, "type": str(rs[0]["constraint_type"]).upper(), "columns": [r["column_name"] for r in by_ordinal(rs)]})


def model_foreign_keys(m, rows, src):
    rows = answer_rows(rows, "foreign_keys")
    groups = grouped(rows, lambda r: (object_key(r["schema_name"] or "", r["table_name"]), r["constraint_name"]))
    for (okey, name), rs in sorted(groups.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        rs, first = by_ordinal(rs), rs[0]
        m["foreign_keys"].append(
            {
                "name": name,
                "from": okey,
                "from_columns": [r["column_name"] for r in rs],
                "to": object_key(first["ref_schema_name"] or "", first["ref_table_name"]),
                "to_columns": [r["ref_column_name"] for r in rs],
                "enabled": as_bool(first["is_enabled"]),
                "trusted": as_bool(first["is_trusted"]),
            }
        )


def model_indexes(m, rows, src):
    rows = answer_rows(rows, "indexes")
    for (okey, name), rs in grouped(rows, lambda r: (object_key(r["schema_name"] or "", r["table_name"]), r["index_name"])).items():
        o = m["objects"].get(okey)
        if o is None:
            continue
        key_rows = [r for r in by_ordinal(rs) if r["column_name"] is not None and not as_bool(r["is_included"]) and (as_int(r["ordinal"]) or 0) > 0]
        o["indexes"].append(
            {
                "name": name,
                "type": rs[0]["index_type"],
                "unique": bool(as_bool(rs[0]["is_unique"])),
                "primary": bool(as_bool(rs[0]["is_primary_key"])),
                "columns": [r["column_name"] for r in key_rows],
                "included": [r["column_name"] for r in rs if as_bool(r["is_included"])],
            }
        )


def model_statistics(m, rows, src):
    for r in answer_rows(rows, "statistics"):
        okey = object_key(r["schema_name"] or "", r["table_name"])
        m["statistics"].setdefault((okey, r["column_name"]), []).append(
            {
                "name": r["stats_name"],
                "last_updated": as_text(r["last_updated"]),
                "rows": as_int(r["stats_rows"]),
                "rows_sampled": as_int(r["rows_sampled"]),
                "modification_counter": as_int(r["modification_counter"]),
                "min_value": as_text(r["min_value"]),
                "max_value": as_text(r["max_value"]),
                "null_rows": as_int(r["null_rows"]),
                "distinct_estimate": as_int(r["distinct_estimate"]),
            }
        )


def model_frequent_values(m, rows, src):
    rows = answer_rows(rows, "frequent_values")
    for (okey, column, name), rs in grouped(rows, lambda r: (object_key(r["schema_name"] or "", r["table_name"]), r["column_name"], r["stats_name"])).items():
        first = rs[0]
        m["frequent"].setdefault((okey, column), []).append(
            {
                "name": name,
                "last_updated": as_text(first["last_updated"]),
                "rows": as_int(first["stats_rows"]),
                "rows_sampled": as_int(first["rows_sampled"]),
                "modification_counter": as_int(first["modification_counter"]),
                "distinct_values": as_int(first["distinct_values"]),
                "values": [[as_text(r["value"], "top_value"), as_int(r["frequency"])] for r in sorted(rs, key=lambda r: as_int(r["value_rank"]) or 0)],
            }
        )


def model_facts(m, rows, src):
    m["facts"] += [(r["fact"], as_text(r["value"])) for r in answer_rows(rows, "facts")]


def odata_tag(src, prefix, tag):
    return "{" + src["namespaces"][prefix] + "}" + tag


def odata_aliases(root, src):
    aliases = {}
    for inc in root.iter(odata_tag(src, "edmx", "Include")):
        if inc.get("Alias"):
            aliases[inc.get("Alias")] = inc.get("Namespace")
    for schema in root.iter(odata_tag(src, "edm", "Schema")):
        if schema.get("Alias"):
            aliases[schema.get("Alias")] = schema.get("Namespace")
    return aliases


def odata_qualified(name, aliases):
    head, _, tail = (name or "").rpartition(".")
    return aliases.get(head, head) + "." + tail if head else (name or "")


def odata_has_term(el, src, aliases):
    return any(odata_qualified(a.get("Term"), aliases) == src["aggregation_term"] for a in el.findall(odata_tag(src, "edm", "Annotation")))


def odata_type_parts(types, name, src, aliases):
    et = types.get(odata_qualified(name, aliases))
    if et is None:
        return [], [], []
    props, keys, navs = odata_type_parts(types, et.get("BaseType"), src, aliases) if et.get("BaseType") else ([], [], [])
    own_keys = [pr.get("Name") for k in et.findall(odata_tag(src, "edm", "Key")) for pr in k.findall(odata_tag(src, "edm", "PropertyRef"))]
    return (props + et.findall(odata_tag(src, "edm", "Property")), own_keys or keys, navs + et.findall(odata_tag(src, "edm", "NavigationProperty")))


def odata_column(p, ordinal, src):
    c = new_column(p.get("Name"), ordinal, p.get("Type"), src["type_classes"])
    length = p.get("MaxLength")
    c.update(
        nullable=as_bool(p.get("Nullable") or src["nullable_default"]),
        max_length=None if length == src["unbounded_length"] else as_int(length),
        precision=as_int(p.get("Precision")),
        scale=as_int(p.get("Scale")),
    )
    return c


def odata_set(m, es, container_name, container_agg, targets, types, src, aliases):
    props, keys, navs = odata_type_parts(types, es.get("EntityType"), src, aliases)
    name = es.get("Name")
    o = new_object("", name, src["object_type"], False)
    o["columns"] = [odata_column(p, i, src) for i, p in enumerate(props, 1)]
    if keys:
        o["keys"].append({"name": src["key_type"], "type": src["key_type"], "columns": keys})
    m["objects"][o["key"]] = o
    if container_agg or odata_has_term(es, src, aliases) or container_name + "/" + name in targets:
        m["aggregation"]["sets"].append(name)
    bindings = {b.get("Path"): b.get("Target") for b in es.findall(odata_tag(src, "edm", "NavigationPropertyBinding"))}
    for nav in navs:
        target = bindings.get(nav.get("Name"))
        if not target or (nav.get("Type") or "").startswith(src["collection_prefix"]):
            continue
        rcs = nav.findall(odata_tag(src, "edm", "ReferentialConstraint"))
        m["foreign_keys"].append(
            {
                "name": nav.get("Name"),
                "from": o["key"],
                "from_columns": [rc.get("Property") for rc in rcs],
                "to": target.split("/")[-1],
                "to_columns": [rc.get("ReferencedProperty") for rc in rcs],
                "enabled": None,
                "trusted": None,
            }
        )


def model_odata(m, text, src):
    root = ElementTree.fromstring(text.encode())
    aliases = odata_aliases(root, src)
    types, targets = {}, set()
    for anns in root.iter(odata_tag(src, "edm", "Annotations")):
        if odata_has_term(anns, src, aliases):
            head, _, tail = (anns.get("Target") or "").partition("/")
            targets.add(odata_qualified(head, aliases) + ("/" + tail if tail else ""))
    schemas = list(root.iter(odata_tag(src, "edm", "Schema")))
    for schema in schemas:
        for et in schema.findall(odata_tag(src, "edm", "EntityType")):
            types[schema.get("Namespace") + "." + et.get("Name")] = et
    for schema in schemas:
        for container in schema.findall(odata_tag(src, "edm", "EntityContainer")):
            cname = schema.get("Namespace") + "." + container.get("Name")
            container_agg = odata_has_term(container, src, aliases) or cname in targets
            m["aggregation"]["all"] = m["aggregation"]["all"] or container_agg
            for es in container.findall(odata_tag(src, "edm", "EntitySet")):
                odata_set(m, es, cname, container_agg, targets, types, src, aliases)


MODEL_READERS = {
    "tables": model_tables,
    "odata_metadata": model_odata,
    "columns": model_columns,
    "keys": model_keys,
    "foreign_keys": model_foreign_keys,
    "indexes": model_indexes,
    "statistics": model_statistics,
    "frequent_values": model_frequent_values,
    "facts": model_facts,
}


def build_model(src, answers):
    m = new_model()
    for kind in kit_data("answers")["model_order"]:
        if kind in answers and answers[kind] is not None:
            MODEL_READERS[kind](m, answers[kind], src)
            m["kinds"].append(kind)
    return m
