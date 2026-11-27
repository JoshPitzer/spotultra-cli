def source_setup(req):
    s = req["source"]
    return {"name": s["name"], "file": s["file"], "connection_type": s["connection_type"], "chain": s["chain"], "src": s["resolved"]}


def origins():
    return settings()["relationships"]["origins"]


def outcomes():
    return settings()["relationships"]["outcomes"]


def question_name(template_key, **values):
    return fill(settings()["question_names"][template_key], values)


def answer_file(q):
    return q["name"] + settings()["answer_extensions"][q["answer"]]


def new_question(q, name, kind, **fields):
    out = {
        "name": name,
        "kind": kind,
        "object": None,
        "column": None,
        "relationship": None,
        "strategy": None,
        "est_rows": None,
        "est_bytes": None,
        "index_support": None,
        "order": [0, 0, 0, 0],
        "metadata": False,
        "skip": None,
        "path": None,
        "query": None,
    }
    out.update(q)
    out.update(fields, name=name, kind=kind)
    return out


def metadata_questions(asker):
    return [new_question(q, question_name("metadata", kind=q["kind"]), q["kind"], metadata=True) for q in asker.metadata()]


def pipeline_item(q):
    item = {"name": q["name"], "query": q["query"], "file": answer_file(q)}
    if q.get("path"):
        item["path"] = q["path"]
    return item


def size_order(o):
    b = None if o["is_view"] else o["bytes"]
    return (b is None, b or 0, o["row_count"] or 0, o["key"])


def plan_read(o, asker, src, budget, spent):
    e = {"strategy": None, "est_rows": None, "est_bytes": None, "note": None}
    if src["sizing"] == "count":
        e.update(strategy="service", note=message("service"))
        return e
    b, rows, n = (None if o["is_view"] else o["bytes"]), o["row_count"], budget["sample_rows"]
    if b is None:
        if budget["allow_unsized"] and asker.can_cap():
            e.update(strategy="capped", est_rows=n, note=message("capped", rows=n))
        else:
            e.update(strategy="skip", note=message("unsized"))
        return e
    if b <= budget["full_scan_max_bytes"]:
        e.update(strategy="whole", est_rows=rows, est_bytes=b, note=message("whole", size=fmt_bytes(b)))
    elif asker.can_sample():
        take = min(n, rows) if rows else n
        e.update(
            strategy="sample", est_rows=take, est_bytes=int(b * take / rows) if rows else b, note=message("sample", size=fmt_bytes(b), rows=rows, sample=take)
        )
    else:
        e.update(strategy="skip", note=message("no_sampling", size=fmt_bytes(b)))
        return e
    if e["est_bytes"] > budget["max_scan_bytes_per_source"]:
        e.update(strategy="skip", note=message("over_source", note=e["note"], cap=fmt_bytes(budget["max_scan_bytes_per_source"])))
    elif spent + e["est_bytes"] > budget["max_scan_bytes_total"]:
        e.update(strategy="skip", note=message("over_run", note=e["note"], cap=fmt_bytes(budget["max_scan_bytes_total"])))
    return e


def trusted(st, budget):
    rows, sampled, mods = st["rows"], st["rows_sampled"], st["modification_counter"]
    if not rows or sampled is None or mods is None:
        return False
    return sampled / rows >= budget["stats_min_sampled_share"] and mods / rows <= budget["stats_max_modified_share"]


def freshest_trusted(entries, budget):
    best = None
    for st in entries:
        if trusted(st, budget) and (best is None or (st["last_updated"] or "") > (best["last_updated"] or "")):
            best = st
    return best


def usable_statistics(model, o, col, budget):
    return freshest_trusted(model["statistics"].get((o["key"], col["name"]), []), budget)


def usable_frequent_values(model, o, col, src, opts, budget):
    if col["type_class"] not in src["top_values_classes"] or opts["top_values"] <= 0:
        return None
    fv = freshest_trusted(model["frequent"].get((o["key"], col["name"]), []), budget)
    if fv is None or not 0 < (fv["distinct_values"] or 0) <= opts["top_values_max_distinct"]:
        return None
    return dict(fv, values=fv["values"][: opts["top_values"]])


def unique_columns(o):
    a = kit_data("answers")
    out = {k["columns"][0] for k in o["keys"] if k["type"] in a["primary_key_types"] + a["unique_types"] and len(k["columns"]) == 1}
    return out | {ix["columns"][0] for ix in o["indexes"] if ix["unique"] and len(ix["columns"]) == 1}


def expand_measures(names, src):
    a = kit_data("answers")
    out = []
    for n in names:
        out += [a["cast_prefix"] + t for t in (src.get("cast") or {}).get("targets", {})] if n == a["cast_measure"] else [n]
    return out


def column_plan(o, col, model, src, budget, opts, uniques):
    a = kit_data("answers")
    labels = a["read_labels"]
    wanted = expand_measures((src.get("measures_by_class") or {}).get(col["type_class"], []), src)
    covered = {}
    if col["nullable"] is False:
        covered.update({m: labels["catalog"] for m in a["catalog_cover"]["not_null"]})
        if col["name"] in uniques:
            covered.update({m: labels["catalog"] for m in a["catalog_cover"]["unique_not_null"]})
    st = usable_statistics(model, o, col, budget)
    if st is not None:
        for m in a["statistics_cover"]:
            covered.setdefault(m, labels["statistics"])
    covered = {m: v for m, v in covered.items() if m in wanted}
    return {
        "covered": covered,
        "ask": [m for m in wanted if m not in covered],
        "stats": st,
        "frequent": usable_frequent_values(model, o, col, src, opts, budget),
    }


def table_plan(o, e, model, src, budget, opts):
    uniques = unique_columns(o)
    cols = {c["name"]: column_plan(o, c, model, src, budget, opts, uniques) for c in o["columns"]}
    n_distinct = sum(1 for p in cols.values() if "distinct" in p["ask"])
    approx = "distinct_approx" in (src.get("measures") or {}) and (
        (e["est_rows"] or 0) > opts["exact_distinct_max_rows"] or n_distinct > opts["exact_distinct_max_columns"]
    )
    asks = [(c, "distinct_approx" if approx and m == "distinct" else m) for c in o["columns"] for m in cols[c["name"]]["ask"]]
    return cols, asks, approx


def make_plan(model, setup, req):
    src, budget, opts = setup["src"], req["budget"], req["options"]
    asker = questions_for(src, budget, opts)
    objs = sorted(model["objects"].values(), key=size_order)
    tables, questions, spent = [], [], 0
    for idx, o in enumerate(objs, 1):
        e = plan_read(o, asker, src, budget, spent)
        e.update(index=idx, object=o["key"], measurable=asker.can_measure(model, o))
        e["columns"], asks, e["approx"] = table_plan(o, e, model, src, budget, opts)
        e["measure_note"] = None if e["measurable"] else (src.get("not_measured_reason") or message("no_measure_query"))
        tables.append(e)
        if e["strategy"] == "skip":
            continue
        first_question = len(questions)
        base = {"object": o["key"], "strategy": e["strategy"], "est_rows": e["est_rows"], "est_bytes": e["est_bytes"]}
        if e["measurable"] and (asks or (e["strategy"] == "whole" and budget["exact_row_count"])):
            for part, q in enumerate(asker.measure_parts(o, e["strategy"], asks), 1):
                questions.append(new_question(q, question_name("measures", table=idx, part=part), "measures", order=[1, idx, 0, part], **base))
        if src["sizing"] == "count" or (budget["exact_row_count"] and e["strategy"] in ("sample", "capped")):
            questions.append(
                new_question(
                    asker.row_count(o),
                    question_name("row_count", table=idx),
                    "row_count",
                    order=[1, idx, 1, 0],
                    **dict(base, est_rows=o["row_count"], est_bytes=None),
                )
            )
        table_reads = questions[first_question:]
        size = sum((o["bytes"] if q["kind"] == "row_count" else q["est_bytes"]) or 0 for q in table_reads)
        if size > budget["max_scan_bytes_per_source"] or spent + size > budget["max_scan_bytes_total"]:
            limit = "max_scan_bytes_per_source" if size > budget["max_scan_bytes_per_source"] else "max_scan_bytes_total"
            reason = "over_source" if limit == "max_scan_bytes_per_source" else "over_run"
            e.update(strategy="skip", note=message(reason, note=e["note"], cap=fmt_bytes(budget[limit])))
            del questions[first_question:]
        else:
            spent += size
        e["base_scan_bytes"] = size
    rels, rel_questions, spent = plan_relationships(model, req, asker, src, objs, spent)
    top_count, spent = reserve_top_reads(tables, model, asker, src, opts, budget, spent)
    return {"tables": tables, "relationships": rels, "questions": questions + rel_questions, "spent": spent, "top_count": top_count, "asker": asker}


def reserve_top_reads(tables, model, asker, src, opts, budget, spent):
    top_count = 0
    for e in tables:
        e["top_parts"] = 0
        if not asker.can_top() or not opts["top_values"] or e["strategy"] in ("skip", "service"):
            continue
        obj = model["objects"][e["object"]]
        cols = [c for c in obj["columns"] if c["type_class"] in src["top_values_classes"] and e["columns"][c["name"]]["frequent"] is None]
        count = len(asker.top_chunks(cols))
        cost = e["est_bytes"] or 0
        if cost:
            count = min(count, (budget["max_scan_bytes_total"] - spent) // cost, (budget["max_scan_bytes_per_source"] - e["base_scan_bytes"]) // cost)
        e["top_parts"] = count
        if cost:
            e["approved_bytes"] = e["base_scan_bytes"] + count * cost
        top_count += count
        spent += count * cost
    return top_count, spent


def known_distinct(e, c, t):
    vals = (t or {}).get("columns", {}).get(c["name"], {})
    for m in ("distinct", "distinct_approx"):
        if vals.get(m) is not None:
            return as_int(vals[m])
    cp = e["columns"][c["name"]]
    if cp["covered"].get("distinct") == kit_data("answers")["read_labels"]["statistics"] and cp["stats"]:
        return cp["stats"]["distinct_estimate"]
    return None


def low_variety(e, c, t, src, opts):
    d = known_distinct(e, c, t)
    return c["type_class"] in src["top_values_classes"] and d is not None and 0 < d <= opts["top_values_max_distinct"]


def top_value_questions(plan, model, measured, setup, req):
    asker, src, budget, opts = plan["asker"], setup["src"], req["budget"], req["options"]
    if not asker.can_top() or opts["top_values"] <= 0:
        return []
    out, sep = [], settings()["list_separator"]
    for e in plan["tables"]:
        if e["strategy"] in ("skip", "service"):
            continue
        o = model["objects"][e["object"]]
        cols = [c for c in o["columns"] if e["columns"][c["name"]]["frequent"] is None and low_variety(e, c, measured["tables"].get(o["key"]), src, opts)]
        for part, ask in enumerate(asker.top_values_parts(o, e["strategy"], cols, opts["top_values"]), 1):
            q = new_question(
                ask,
                question_name("top_values", table=e["index"], part=part),
                "top_values",
                object=o["key"],
                column=sep.join(ask["columns"]),
                strategy=e["strategy"],
                est_rows=e["est_rows"],
                est_bytes=e["est_bytes"],
                order=[1, e["index"], 2, part],
            )
            if part > e["top_parts"]:
                q["skip"] = message("top_over_run", cap=fmt_bytes(budget["max_scan_bytes_total"]))
            out.append(q)
    return out
