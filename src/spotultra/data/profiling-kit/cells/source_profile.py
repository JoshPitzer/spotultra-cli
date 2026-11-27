def table_row(o, e, t, setup, stage):
    if t.get("row_count") is not None:
        rows_total = t["row_count"]
    elif e["strategy"] == "whole" and t.get("rows") is not None:
        rows_total = t["rows"]
    else:
        rows_total = o["row_count"]
    failed = t.get("failed") or []
    statuses = settings()["statuses"]
    status = (
        statuses["skipped"]
        if e["strategy"] == "skip"
        else statuses["planned"]
        if stage == "planned"
        else statuses["failed"]
        if failed or t.get("incomplete")
        else statuses["ok"]
    )
    return {
        "source": o["key"],
        "item": o["key"],
        "schema_name": o["schema"],
        "object_name": o["name"],
        "location": setup["name"],
        "format": settings()["source_format"],
        "status": status,
        "error": message("incomplete_aggregate", name=t["incomplete"]) if t.get("incomplete") else message("empty_answer", name=failed[0]) if failed else None,
        "rows_total": rows_total,
        "rows_profiled": t.get("rows"),
        "sampled": e["strategy"] in ("sample", "capped"),
        "size_bytes": None if o["is_view"] else o["bytes"],
        "size_method": setup["src"]["sizing"],
        "strategy": e["strategy"],
        "est_scan_bytes": e.get("approved_bytes", e.get("base_scan_bytes", e["est_bytes"])),
        "plan_note": join_notes(e["note"], e["measure_note"]),
    }


def column_note(e, t, used, stage):
    if e["strategy"] == "skip":
        return message("table_skipped", note=e["note"])
    if not e["measurable"]:
        return e["measure_note"]
    if t.get("incomplete"):
        return message("incomplete_aggregate", name=t["incomplete"])
    if used:
        return None
    if stage == "planned":
        return message("planned")
    if t.get("failed"):
        return message("empty_answer", name=t["failed"][0])
    return None


def column_top(c, e, t):
    labels = kit_data("answers")["read_labels"]
    top, cp = t.get("top", {}).get(c["name"]), e["columns"][c["name"]]
    if top is not None:
        return top, labels.get(e["strategy"]), None
    if cp["frequent"] is not None:
        return cp["frequent"]["values"], labels["statistics"], cp["frequent"]["last_updated"]
    return None, None, None


def source_column_row(o, c, e, t, rows_total, stage):
    a, s = kit_data("answers"), settings()
    labels = a["read_labels"]
    cat, stat = labels["catalog"], labels["statistics"]
    cp = e["columns"][c["name"]]
    vals = t.get("columns", {}).get(c["name"], {})
    st, read, rows_read = cp["stats"], labels.get(e["strategy"]), t.get("rows")
    used = {read} if vals else set()
    nn = next((as_int(vals[m]) for m in ("nonnull", "nonnull_any") if vals.get(m) is not None), None)
    cover = cp["covered"]
    nulls_cover = {cover.get("nonnull"), cover.get("nonnull_any")}
    nulls = None
    if nn is not None and rows_read is not None:
        nulls = rows_read - nn
    elif cat in nulls_cover:
        nulls = 0
        used.add(cat)
    elif stat in nulls_cover and st["null_rows"] is not None:
        nulls = st["null_rows"]
        used.add(stat)
    distinct = exact = None
    if vals.get("distinct") is not None or vals.get("distinct_approx") is not None:
        distinct, exact = as_int(vals.get("distinct", vals.get("distinct_approx"))), vals.get("distinct") is not None
    elif cover.get("distinct") == cat:
        distinct = rows_read if e["strategy"] in ("sample", "capped") else rows_total
        exact = distinct is not None
        used.add(cat)
    elif cover.get("distinct") == stat:
        distinct, exact = st["distinct_estimate"], False
        used.add(stat)
    lo, hi = as_text(vals.get("min")), as_text(vals.get("max"))
    if lo is None and hi is None and cover.get("min") == stat:
        lo, hi = st["min_value"], st["max_value"]
        used.add(stat)
    prefix = a["cast_prefix"]
    casts = {k[len(prefix) :]: as_int(v) for k, v in vals.items() if k.startswith(prefix)}
    castable = json.dumps({k: percent(v, nn, "share") for k, v in casts.items() if v is not None}) if casts and nn else None
    stats_updated = st["last_updated"] if stat in used else None
    _, top_source, top_updated = column_top(c, e, t)
    used.add(top_source)
    label = s["measure_source_separator"].join(x for x in (cat, stat, read) if x in used) or labels["none"]
    return {
        "source": o["key"],
        "ordinal": c["ordinal"],
        "column_name": c["name"],
        "data_type": c["data_type"],
        "type_class": c["type_class"],
        "nulls": nulls,
        "distinct_count": distinct,
        "distinct_exact": exact,
        "min_value": lo,
        "max_value": hi,
        "mean": as_float(vals.get("mean")),
        "stddev": as_float(vals.get("stdev")),
        "min_length": as_int(vals.get("min_len")),
        "max_length": as_int(vals.get("max_len")),
        "blank_count": as_int(vals.get("blank")),
        "castable_json": castable,
        "type_max_length": c["max_length"],
        "precision": c["precision"],
        "scale": c["scale"],
        "nullable": c["nullable"],
        "collation": c["collation"],
        "measure_source": label,
        "measure_note": column_note(e, t, used - {None}, stage),
        "stats_updated": stats_updated or top_updated,
    }


def value_rows(o, c, e, t):
    top = column_top(c, e, t)[0] or []
    return [{"source": o["key"], "column_name": c["name"], "value": as_text(value), "count": as_int(count)} for value, count in top]


def key_column(columns, table, names):
    return columns.get((table, names[0])) if len(names) == 1 else None


def relationship_row(r, measured, tables, columns, stage):
    m = measured["relationships"].get(r["number"], {})
    status = r["status"]
    if status == outcomes()["planned"] and stage == settings()["source_done_stage"]:
        status = (
            outcomes()["failed"]
            if m.get("failed") or m.get("orphan_rows") is None or (not r["parent_unique"] and m.get("duplicate_keys") is None)
            else outcomes()["checked"]
        )
    sep, orphans = settings()["list_separator"], m.get("orphan_rows")
    child, parent = key_column(columns, r["from_object"], r["from_columns"]), key_column(columns, r["to_object"], r["to_columns"])
    rows = (tables.get(r["from_object"]) or {}).get("rows_total")
    whole = child is not None and not (tables.get(r["from_object"]) or {}).get("sampled") and child["nulls"] is not None and rows is not None
    with_key = rows - child["nulls"] if whole and orphans is not None else None
    if with_key is not None and orphans > with_key:
        status, with_key = outcomes()["failed"], None
    note = r["note"] if with_key is not None or orphans is None else join_notes(r["note"], message("keyed_rows_unknown", orphans=orphans))
    return {
        "from_source": r["from_object"],
        "from_columns": sep.join(r["from_columns"]),
        "to_source": r["to_object"],
        "to_columns": sep.join(r["to_columns"]),
        "single_column": len(r["from_columns"]) == len(r["to_columns"]) == 1,
        "origin": r["origin"],
        "outcome": status,
        "from_rows_with_key": with_key,
        "matched_rows": None if with_key is None else with_key - orphans,
        "from_distinct_keys": child["distinct_count"] if with_key is not None else None,
        "to_distinct_keys": parent["distinct_count"] if with_key is not None and parent else None,
        "to_keys_referenced": child["distinct_count"] if with_key is not None and orphans == 0 else None,
        "type_mismatch": r["type_mismatch"],
        "to_duplicate_keys": m.get("duplicate_keys"),
        "est_scan_bytes": r["est_bytes"],
        "note": note,
    }


def key_rows(o):
    sep, kinds, primary = settings()["list_separator"], settings()["key_kinds"], kit_data("answers")["primary_key_types"]
    return [{"source": o["key"], "columns": sep.join(k["columns"]), "kind": kinds["primary_key" if k["type"] in primary else "unique"]} for k in o["keys"]]


def source_status(stage, tables):
    statuses = settings()["statuses"]
    states = {t["status"] for t in tables}
    if stage == "planned":
        return statuses["planned"]
    if statuses["failed"] in states:
        return statuses["partial"] if states - {statuses["failed"]} else statuses["failed"]
    return statuses["ok"]


def planned_questions(view):
    plan = view["plan"]
    requested = {r["number"] for r in plan["relationships"] if r["origin"] != origins()["declared"] and r["status"] == outcomes()["planned"]}
    live = [q for q in plan["questions"] if not q["skip"] and q["relationship"] not in requested]
    return {"by_kind": count_by(live, "kind"), "top_values_at_most": plan["top_count"], "est_scan_bytes": plan["spent"]}


def source_rows(state, view):
    stage, model, plan, measured = state["stage"], view["model"], view["plan"], view["measured"]
    rows = {"tables": [], "columns": [], "keys": [], "relationships": [], "values": []}
    inconsistent = False
    for e in plan["tables"]:
        o = model["objects"][e["object"]]
        t = measured["tables"].get(o["key"]) or {}
        trow = table_row(o, e, t, view["setup"], stage)
        rows["tables"].append(trow)
        population = trow["rows_profiled"]
        if population is None and not trow["sampled"]:
            population = trow["rows_total"]
        for c in o["columns"]:
            column = source_column_row(o, c, e, t, trow["rows_total"], stage)
            values = value_rows(o, c, e, t)
            nulls = column["nulls"]
            nonnull = population - nulls if population is not None and nulls is not None else None
            if stage == settings()["source_done_stage"] and not consistent_frequencies(((v["value"], v["count"]) for v in values), population, nonnull, nulls):
                inconsistent = True
                reason = message("inconsistent_frequencies", column=c["name"])
                trow.update(status=settings()["statuses"]["failed"], error=reason)
                column["measure_note"] = reason
                if nulls is not None and (nulls < 0 or (population is not None and nulls > population)):
                    column["nulls"] = None
            else:
                rows["values"].extend(values)
            rows["columns"].append(column)
        rows["keys"] += key_rows(o)
    tables = {row["source"]: row for row in rows["tables"]}
    columns = {(row["source"], row["column_name"]): row for row in rows["columns"]}
    rows["relationships"] = [relationship_row(r, measured, tables, columns, stage) for r in plan["relationships"]]
    return rows, inconsistent


def source_head(req, state, view, present, status):
    progress = status_doc(state, view["known"], present)
    return {
        "run_id": req["run_id"],
        "request_file": request_file,
        "status": status,
        "route": settings()["source_route"],
        "stage": state["stage"],
        "questions": progress["questions"],
        "measure_pass": planned_questions(view),
        "skipped": state["skipped"],
    }


def write_result(engine, req, state, view, present):
    rows, inconsistent = source_rows(state, view)
    status = source_status(state["stage"], rows["tables"])
    statuses = settings()["statuses"]
    if (
        inconsistent
        or any(t.get("incomplete") for t in view["measured"]["tables"].values())
        or (status == statuses["ok"] and (state["empty"] or any(row["outcome"] == outcomes()["failed"] for row in rows["relationships"])))
    ):
        status = statuses["partial"]
    head = source_head(req, state, view, present, status)
    if state["stage"] != settings()["source_done_stage"] or head["status"] == settings()["statuses"]["failed"]:
        return put_json(engine, run_file(req["run_id"], "result"), dict(head, **rows))
    proof = settings()["inventory_provenance"]
    catalog_kind = kit_data("answers")["catalog_questions"][req["source"]["resolved"]["style"]][0]
    provenance = {proof["field"]: proof["current"]} if catalog_kind in view["model"]["kinds"] else {}
    head.update(provenance)
    return store_profile(
        engine, req["store"], rows, head["status"], lambda held: put_json(engine, run_file(req["run_id"], "result"), dict(head, **held)), provenance
    )
