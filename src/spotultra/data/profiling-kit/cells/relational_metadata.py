def answer_rows(rows, kind):
    cols = kit_data("answers")["kinds"][kind]
    out = []
    for r in rows or []:
        low = {str(k).lower(): v for k, v in r.items()}
        out.append({c: low.get(c) for c in cols})
    return out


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
