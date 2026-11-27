def file_rules():
    return kit_data("file_route")


def file_dialect(engine):
    return file_rules()["dialects"][engine.dialect]


def file_quote(engine, name):
    return quote(name, file_dialect(engine)["quote"])


def file_type_class(data_type):
    return type_class(data_type, file_rules()["type_classes"])


def pick_files(files, fraction):
    k = max(1, min(len(files), ceil_count(len(files), fraction)))
    step = len(files) / k
    return [files[int(i * step)] for i in range(k)]


def parse_memory(text):
    rule = file_rules()["memory_units"]
    if text is None:
        return None
    m = re.match(rule["pattern"], str(text))
    if not m:
        return None
    unit = (m.group(2) or rule["default_unit"]).lower()
    if unit not in rule["units"]:
        return None
    return int(float(m.group(1)) * rule["units"][unit])


def memory_cap(budget, memory):
    cap = budget["max_scan_bytes_per_source"]
    if not memory:
        return cap, message("memory_unknown", cap=fmt_bytes(cap))
    cap = min(cap, int(memory * budget["memory_share"]))
    return cap, message("memory", memory=fmt_bytes(memory), share=budget["memory_share"], cap=fmt_bytes(cap))


def expand_sources(engine, req):
    found = []
    for s in req["sources"]:
        if not s.get("expand"):
            found.append(s)
            continue
        for item, path, fmt in engine.datasets(s["path"], req["datasets"]):
            found.append(dict(s, name=item, item=item, path=path, format=fmt, expand=False))
    req["sources"] = found


def check_file_sources(req):
    names = set()
    for s in req["sources"]:
        if not s.get("name") or not s.get("path"):
            raise ValueError(message("source_needs_name_path"))
        s.setdefault("item", s["name"])
        s["name"] = safe_name(s["name"])
        if s["name"] in names:
            raise ValueError(message("duplicate_source", name=s["name"]))
        names.add(s["name"])
        s.setdefault("format", file_rules()["default_format"])


def column_alias(index, measure):
    return fill(file_rules()["alias"], {"index": index, "measure": measure})


def cast_alias(index, label):
    return fill(file_rules()["cast_alias"], {"index": index, "label": label})


def column_items(engine, index, name, tc, exact, opts):
    rules, dialect = file_rules(), file_dialect(engine)
    c = file_quote(engine, name)

    def item(expr, alias):
        return fill(rules["aggregate_item"], {"expr": expr, "alias": alias})

    out = [item(fill(rules["measures"]["nonnull"], {"column": c}), column_alias(index, "nonnull"))]
    for m in rules["measures_by_class"].get(tc, []):
        if m == "cast":
            out += [item(fill(rules["measures"]["cast"], {"column": c, "target": target}), cast_alias(index, label)) for label, target in rules["cast_probes"]]
        elif m == "distinct" and not exact:
            out.append(item(fill(dialect["approx_distinct"], {"column": c, "rsd": opts["approx_rsd"]}), column_alias(index, m)))
        else:
            out.append(item(fill(rules["measures"][m], {"column": c}), column_alias(index, m)))
    return out


def file_column_row(index, name, dtype, tc, rows, exact, agg):

    def get(m):
        return agg.get(column_alias(index, m))

    nn = as_int(get("nonnull")) or 0
    row = {
        "ordinal": index + 1,
        "column_name": name,
        "data_type": dtype,
        "type_class": tc,
        "rows": rows,
        "nulls": rows - nn,
        "null_pct": percent(rows - nn, rows) if rows else None,
        "distinct_count": as_int(get("distinct")),
        "distinct_exact": exact if column_alias(index, "distinct") in agg else None,
        "min_value": as_text(get("min")),
        "max_value": as_text(get("max")),
        "mean": as_float(get("mean")),
        "stddev": as_float(get("stdev")),
        "min_length": as_int(get("min_len")),
        "max_length": as_int(get("max_len")),
        "blank_count": as_int(get("blank")),
        "castable_json": None,
    }
    if "cast" in file_rules()["measures_by_class"].get(tc, []) and nn:
        probes = {label: as_int(agg.get(cast_alias(index, label))) for label, _ in file_rules()["cast_probes"]}
        row["castable_json"] = json.dumps({lb: percent(n, nn, "share") for lb, n in probes.items()})
    return row


def add_top_values(engine, view, out, opts):
    rules = file_rules()
    low = [r for r in out if r["distinct_count"] is not None and 0 < r["distinct_count"] <= opts["listed_values"]]
    if not low:
        return []
    branches = [fill(rules["top_values_branch"], {"ordinal": r["ordinal"], "column": file_quote(engine, r["column_name"]), "view": view}) for r in low]
    res = engine.query(fill(rules["top_values_query"], {"branches": rules["union"].join(branches)}))
    by = {}
    for x in res:
        by.setdefault(int(x["o"]), []).append([as_text(x["v"], "top_value"), int(x["n"])])
    listed = []
    for r in low:
        values = by.get(r["ordinal"], [])
        r["distinct_count"], r["distinct_exact"] = len(values), True
        if len(values) <= opts["listed_values"]:
            listed += [{"column_name": r["column_name"], "value": v, "count": n} for v, n in values]
    return listed


def profile_columns(engine, view, rows, opts):
    rules = file_rules()
    cols = engine.columns(view)
    exact = rows <= opts["exact_distinct_max_rows"] and len(cols) <= opts["exact_distinct_max_columns"]
    items, plan = [], []
    for i, (name, dtype) in enumerate(cols):
        tc = file_type_class(dtype)
        items += column_items(engine, i, name, tc, exact, opts)
        plan.append((i, name, dtype, tc))
    agg = engine.query(fill(rules["aggregate_query"], {"items": rules["item_separator"].join(items), "view": view}))[0] if items else {}
    out = [file_column_row(i, name, dtype, tc, rows, exact, agg) for i, name, dtype, tc in plan]
    return out, add_top_values(engine, view, out, opts)


def key_type(c):
    rule = file_rules()["key_types"]
    t = c["data_type"].lower()
    if c["type_class"] == rule["text_class"]:
        return True
    if c["type_class"] != rule["number_class"] or t.startswith(tuple(rule["fraction_prefixes"])):
        return False
    m = re.match(rule["decimal_scale_pattern"], t)
    return not m or m.group(1) == rule["whole_scale"]


def find_keys(engine, view, rows, columns, declared, opts):
    rules = file_rules()
    rule = rules["key_types"]
    keys = []
    if rows == 0:
        return keys
    eligible = [c for c in columns if key_type(c) and c["nulls"] == 0]
    singles = [
        c for c in eligible if c["distinct_count"] is not None and c["distinct_count"] >= rows * (1 if c["distinct_exact"] else rule["approx_key_share"])
    ]
    named = [c for c in singles if key_like(c["column_name"])]
    singles = named + [c for c in singles if c not in named][: rule["unnamed_single_keys"]]
    checks = [[c["column_name"]] for c in singles]
    if not singles:
        ranked = sorted(eligible, key=lambda c: (not key_like(c["column_name"]), -(c["distinct_count"] or 0)))[: opts["key_pair_columns"]]
        checks = [[a["column_name"], b["column_name"]] for i, a in enumerate(ranked) for b in ranked[i + 1 :]]
    for d in declared:
        if d not in checks:
            checks.append(list(d))
    if not checks:
        return keys
    aliases = [fill(rules["key_count_alias"], {"index": i}) for i in range(len(checks))]
    sub = [
        fill(
            rules["key_count_item"], {"columns": rules["item_separator"].join(file_quote(engine, c) for c in ks), "view": view, "index": i, "alias": aliases[i]}
        )
        for i, ks in enumerate(checks)
    ]
    res = engine.query(fill(rules["key_count_query"], {"items": rules["item_separator"].join(sub)}))[0]
    declared_lists = [list(x) for x in declared]
    for i, ks in enumerate(checks):
        d = int(res[aliases[i]])
        kinds = settings()["key_kinds"]
        kind = kinds["declared"] if ks in declared_lists else kinds["candidate"]
        if kind == kinds["candidate"] and d != rows:
            continue
        keys.append(
            {"columns": settings()["list_separator"].join(ks), "kind": kind, "rows": rows, "distinct_count": d, "duplicates": rows - d, "unique": d == rows}
        )
    return keys


def check_join(engine, j, views, rows_of, coltypes):
    rule = file_rules()["join"]
    fv, tv = views[j["from"]], views[j["to_keys"]]
    fc, tc = j["from_columns"], j["to_columns"]
    fq = [file_quote(engine, a) for a in fc]
    tq = [file_quote(engine, b) for b in tc]
    parts = {
        "from_view": fv,
        "to_view": tv,
        "on": rule["and"].join(fill(rule["on_item"], {"from_column": a, "index": i}) for i, a in enumerate(fq)),
        "not_null": rule["and"].join(fill(rule["not_null_item"], {"from_column": a}) for a in fq),
        "not_null_plain": rule["and"].join(fill(rule["not_null_plain_item"], {"from_column": a}) for a in fq),
        "to_keys": rule["list"].join(fill(rule["to_key_item"], {"to_column": b, "index": i}) for i, b in enumerate(tq)),
        "from_keys": rule["list"].join(fill(rule["from_key_item"], {"from_column": a, "index": i}) for i, a in enumerate(fq)),
        "key_match": rule["and"].join(fill(rule["key_match_item"], {"index": i}) for i in range(len(fc))),
    }
    r = engine.query(fill(rule["query"], parts))[0]
    with_key, matched = int(r["with_key"]), int(r["matched"])
    f_keys, t_keys, fkm = int(r["f_keys"]), int(r["t_keys"]), int(r["f_keys_matched"])
    mism = any(file_type_class(coltypes[j["from"]].get(a, "")) != file_type_class(coltypes[j["to"]].get(b, "")) for a, b in zip(fc, tc, strict=True))
    sep = settings()["list_separator"]
    return {
        "from_source": j["from"],
        "from_columns": sep.join(fc),
        "to_source": j["to"],
        "to_columns": sep.join(tc),
        "origin": j["origin"],
        "outcome": settings()["relationships"]["outcomes"]["checked"],
        "from_rows": rows_of[j["from"]],
        "from_rows_with_key": with_key,
        "matched_rows": matched,
        "match_rate": ratio(matched, with_key) if with_key else None,
        "from_distinct_keys": f_keys,
        "unmatched_distinct_keys": f_keys - fkm,
        "to_distinct_keys": t_keys,
        "to_keys_referenced": fkm,
        "to_coverage": ratio(fkm, t_keys) if t_keys else None,
        "type_mismatch": mism,
        "note": j.get("note"),
    }


def plan_source(s, size, budget, spent, memory):
    b, files = size.get("bytes"), size.get("files")
    strategies = settings()["strategies"]
    rows_cap = int(min(s.get("max_rows") or budget["max_rows_profiled"], budget["max_rows_profiled"]))
    bytes_cap, memory_note = memory_cap(budget, memory)
    plan = {
        "strategy": None,
        "est_scan_bytes": None,
        "file_fraction": None,
        "max_rows": rows_cap,
        "size_bytes": b,
        "row_fraction": s.get("sample_fraction"),
        "note": None,
    }
    if b is None:
        if not budget["allow_unsized"]:
            plan.update(strategy=strategies["skip"], note=join_notes(message("unsized_skip"), memory_note))
            return plan
        plan.update(strategy=strategies["capped"], note=join_notes(message("unsized_capped", rows=rows_cap), memory_note))
        return plan
    if b <= budget["full_scan_max_bytes"]:
        plan.update(strategy=strategies["full"], est_scan_bytes=b, note=message("full", size=fmt_bytes(b)))
    elif files and files > 1:
        frac = max(min(budget["sample_target_bytes"], bytes_cap) / b, 1 / files)
        k = max(1, ceil_count(files, frac))
        est = int(b * k / files)
        plan.update(
            strategy=strategies["file_sample"],
            est_scan_bytes=est,
            file_fraction=k / files,
            note=message("file_sample", size=fmt_bytes(b), files=files, k=k, est=fmt_bytes(est)),
        )
    else:
        plan.update(strategy=strategies["row_sample"], est_scan_bytes=b, note=message("row_sample", size=fmt_bytes(b), rows=rows_cap))
    if plan["est_scan_bytes"] > bytes_cap:
        plan.update(strategy=strategies["skip"], note=message("over_source", note=plan["note"], cap=fmt_bytes(bytes_cap)))
    elif spent + plan["est_scan_bytes"] > budget["max_scan_bytes_total"]:
        plan.update(strategy=strategies["skip"], note=message("over_run", note=plan["note"], cap=fmt_bytes(budget["max_scan_bytes_total"])))
    plan["note"] = join_notes(plan["note"], memory_note)
    return plan


def new_file_table(s):
    return {
        "source": s["name"],
        "item": s["item"],
        "location": s["path"],
        "format": s["format"],
        "status": settings()["statuses"]["ok"],
        "error": None,
        "rows_total": None,
        "rows_profiled": None,
        "sampled": False,
        "sample_note": None,
        "column_count": None,
        "keys": None,
        "size_bytes": None,
        "size_files": None,
        "size_method": None,
        "strategy": None,
        "est_scan_bytes": None,
        "plan_note": None,
    }


def register_file_source(engine, s, t, plan, opts, found):
    info = engine.register(s, opts, plan)
    found["views"][s["name"]] = info["view"]
    found["views"][s["name"] + file_rules()["keys_view_suffix"]] = info.get("keys_view") or info["view"]
    t["rows_total"], t["sampled"], t["sample_note"] = info.get("rows_total"), info["sampled"], info.get("note")
    rows = int(engine.query(fill(file_rules()["count_query"], {"view": info["view"]}))[0]["n"])
    t["rows_profiled"] = rows
    if info.get("capped_at") and rows >= info["capped_at"]:
        t["sampled"] = True
        t["sample_note"] = join_notes(t["sample_note"], message("capped_at", rows=info["capped_at"]))
    if t["rows_total"] is None and not t["sampled"]:
        t["rows_total"] = rows
    if info.get("rows_total_estimated"):
        t["sample_note"] = join_notes(t["sample_note"], message("rows_estimated"))
    found["keys_full"][s["name"]] = info.get("keys_full", True)
    found["rows_of"][s["name"]] = rows
    found["coltypes"][s["name"]] = dict(engine.columns(info["view"]))
    return info, rows


def profile_file_source(engine, s, t, plan, opts, found):
    info, rows = register_file_source(engine, s, t, plan, opts, found)
    cols, values = profile_columns(engine, info["view"], rows, opts)
    t["column_count"] = len(cols)
    ks = find_keys(engine, info["view"], rows, cols, s.get("keys") or [], opts)
    t["keys"] = settings()["keys_separator"].join(k["columns"] for k in ks if k["unique"]) or None
    found["columns"] += [dict(c, source=s["name"]) for c in cols]
    found["keys"] += [dict(k, source=s["name"]) for k in ks]
    found["values"] += [dict(v, source=s["name"]) for v in values]


def planned_joins(req):
    return [
        {
            "from": safe_name(j["from"]),
            "to": safe_name(j["to"]),
            "from_columns": list(j["from_columns"]),
            "to_columns": list(j.get("to_columns") or j["from_columns"]),
            "origin": j.get("origin") or settings()["relationships"]["origins"]["requested"],
            "note": j.get("note"),
        }
        for j in req["joins"]
    ]


def failed_join(jj, note, outcome):
    sep = settings()["list_separator"]
    return {
        "from_source": jj["from"],
        "to_source": jj["to"],
        "from_columns": sep.join(jj["from_columns"]),
        "to_columns": sep.join(jj["to_columns"]),
        "origin": jj["origin"],
        "outcome": settings()["relationships"]["outcomes"][outcome],
        "note": note,
    }


def run_joins(engine, req, tables, found):
    ok = {t["source"] for t in tables if t["status"] == settings()["statuses"]["ok"]}
    joins = []
    for jj in planned_joins(req):
        if jj["from"] not in ok or jj["to"] not in ok:
            joins.append(failed_join(jj, message("join_side_failed"), "skipped"))
            continue
        jj["to_keys"] = jj["to"] + file_rules()["keys_view_suffix"]
        if not found["keys_full"].get(jj["to"], True):
            jj["note"] = join_notes(jj.get("note"), message("target_sampled"))
        try:
            joins.append(check_join(engine, jj, found["views"], found["rows_of"], found["coltypes"]))
        except Exception as e:
            joins.append(failed_join(jj, message("join_failed", error=error_text(e)), "failed"))
    return joins


def joined_sources(req):
    named = {safe_name(j[side]) for j in req["joins"] for side in ("from", "to")}
    req["sources"] = [s for s in req["sources"] if s["name"] in named]


def profile_sources(engine, req):
    expand_sources(engine, req)
    check_file_sources(req)
    if req["budget"]["joins_only"]:
        joined_sources(req)
    opts, budget = req["options"], req["budget"]
    statuses, strategies = settings()["statuses"], settings()["strategies"]
    memory = engine.memory_bytes()
    found = {"views": {}, "rows_of": {}, "coltypes": {}, "keys_full": {}, "columns": [], "keys": [], "values": []}
    tables, spent = [], 0
    for s in req["sources"]:
        t = new_file_table(s)
        try:
            size = engine.size(s)
            t.update(size_bytes=size.get("bytes"), size_files=size.get("files"), size_method=size.get("method"))
            plan = plan_source(s, size, budget, spent, memory)
            t.update(strategy=plan["strategy"], est_scan_bytes=plan["est_scan_bytes"], plan_note=plan["note"])
            if plan["strategy"] == strategies["skip"]:
                t["status"] = statuses["skipped"]
            else:
                spent += plan["est_scan_bytes"] or 0
                if budget["size_only"]:
                    t["status"] = statuses["planned"]
                elif budget["joins_only"]:
                    register_file_source(engine, s, t, plan, opts, found)
                else:
                    profile_file_source(engine, s, t, plan, opts, found)
        except Exception as e:
            t["status"], t["error"] = statuses["failed"], error_text(e)
        tables.append(t)
    return tables, found


def run_status(tables):
    statuses = settings()["statuses"]
    failed = [t for t in tables if t["status"] == statuses["failed"]]
    done = [t for t in tables if t["status"] in (statuses["ok"], statuses["planned"], statuses["skipped"])]
    return statuses["ok"] if not failed else (statuses["partial"] if done else statuses["failed"])


def finish(engine, req, status, rows):
    head = {"run_id": req["run_id"], "status": status, "route": settings()["route"], "size_only": req["budget"]["size_only"]}
    put_json(engine, run_file(req["run_id"], "result"), dict(head, **rows))
    return json.dumps(head)


def relate_and_store(engine, req):
    measured = read_json(engine, req["measured"])
    if measured is None:
        raise ValueError(message("no_measured", path=req["measured"]))
    rows = {kind: measured.get(kind) or [] for kind in store_kinds()}
    if req["joins"]:
        tables, found = profile_sources(engine, req)
        rows["relationships"] = run_joins(engine, req, tables, found)
    if measured["status"] == settings()["statuses"]["failed"]:
        return finish(engine, req, measured["status"], rows)
    return store_profile(engine, req["store"], rows, measured["status"], lambda held: finish(engine, req, measured["status"], held))


def run_profile(engine, request):
    req = parse_request(request)
    check_store(req["store"])
    skipped = []
    if req["budget"]["size_only"] and not req["refresh"]:
        held, skipped = stored_profile(engine, req["store"])
        if held is not None:
            return finish(engine, req, held["stored"]["status"], dict(held, skipped=skipped))
    if req["budget"]["joins_only"]:
        return relate_and_store(engine, req)
    tables, found = profile_sources(engine, req)
    rows = {"tables": tables, "columns": found["columns"], "keys": found["keys"], "values": found["values"], "skipped": skipped}
    return finish(engine, req, run_status(tables), rows)
