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
    found["coltypes"][s["name"]] = dict(engine.columns(info["view"]))
    return info, rows


def profile_file_source(engine, s, t, plan, opts, found):
    info, rows = register_file_source(engine, s, t, plan, opts, found)
    cols, values = profile_columns(engine, info["view"], rows, opts)
    ks = find_keys(engine, info["view"], rows, cols, s.get("keys") or [], opts)
    found["columns"] += [dict(c, source=s["name"]) for c in cols]
    found["keys"] += [dict(k, source=s["name"]) for k in ks]
    found["values"] += [dict(v, source=s["name"]) for v in values]


def profile_sources(engine, req):
    expand_sources(engine, req)
    check_file_sources(req)
    if req["budget"]["joins_only"]:
        joined_sources(req)
    opts, budget = req["options"], req["budget"]
    statuses, strategies = settings()["statuses"], settings()["strategies"]
    memory = engine.memory_bytes()
    found = {"views": {}, "coltypes": {}, "keys_full": {}, "columns": [], "keys": [], "values": []}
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
