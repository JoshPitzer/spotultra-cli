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


def new_relationship(number, name, origin, frm, from_cols, to, to_cols, enabled, trusted):
    return {
        "number": number,
        "name": name,
        "origin": origin,
        "from_object": frm,
        "from_columns": list(from_cols),
        "to_object": to,
        "to_columns": list(to_cols),
        "enabled": enabled,
        "trusted": trusted,
        "status": None,
        "parent_unique": None,
        "index_support": None,
        "est_bytes": None,
        "note": None,
        "type_mismatch": None,
        "check": False,
    }


def signature(frm, from_cols, to, to_cols):
    return (frm, tuple(str(c).lower() for c in from_cols), to, tuple(str(c).lower() for c in to_cols))


def resolve_object(model, name):
    objs = model["objects"]
    if name in objs:
        return objs[name]
    low = [o for k, o in objs.items() if k.lower() == str(name).lower()]
    if len(low) == 1:
        return low[0]
    bare = [o for o in objs.values() if str(o["name"]).lower() == str(name).lower()]
    return bare[0] if len(bare) == 1 else None


def column_of(o, name):
    exact = [c for c in o["columns"] if c["name"] == name]
    if exact:
        return exact[0]
    low = [c for c in o["columns"] if str(c["name"]).lower() == str(name).lower()]
    return low[0] if len(low) == 1 else None


def declared_relationships(model, rels):
    declared = {}
    for fk in model["foreign_keys"]:
        r = new_relationship(
            len(rels) + 1, fk["name"], origins()["declared"], fk["from"], fk["from_columns"], fk["to"], fk["to_columns"], fk["enabled"], fk["trusted"]
        )
        declared[signature(fk["from"], fk["from_columns"], fk["to"], fk["to_columns"])] = r
        if fk["enabled"] and fk["trusted"]:
            r.update(status=outcomes()["enforced"], note=message("enforced"))
        else:
            if fk["enabled"] is not None or fk["trusted"] is not None:
                state = message("state_disabled") if fk["enabled"] is False else message("state_not_trusted")
                r["note"] = message("not_enforced", state=state)
            r["check"] = True
        rels.append(r)
    return declared


def requested_relationships(model, req, rels, declared):
    for j in req["joins"]:
        to_cols = j.get("to_columns") or j["from_columns"]
        child, parent = resolve_object(model, j["from"]), resolve_object(model, j["to"])
        r = new_relationship(
            len(rels) + 1,
            j.get("name"),
            j.get("origin") or origins()["requested"],
            child["key"] if child else j["from"],
            j["from_columns"],
            parent["key"] if parent else j["to"],
            to_cols,
            None,
            None,
        )
        missing = [n for n, o in ((j["from"], child), (j["to"], parent)) if o is None]
        bad = [] if missing else [(c, o) for cols, o in ((j["from_columns"], child), (to_cols, parent)) for c in cols if column_of(o, c) is None]
        if missing or bad:
            reason = message("relationship_unknown", name=missing[0]) if missing else message("relationship_column", column=bad[0][0], object=bad[0][1]["key"])
            r.update(status=outcomes()["skipped"], note=join_notes(reason, j.get("note")))
            rels.append(r)
            continue
        r["from_columns"] = [column_of(child, c)["name"] for c in j["from_columns"]]
        r["to_columns"] = [column_of(parent, c)["name"] for c in to_cols]
        same = declared.get(signature(r["from_object"], r["from_columns"], r["to_object"], r["to_columns"]))
        if same is not None:
            same["note"] = join_notes(same["note"], message("requested_declared"), j.get("note"))
            continue
        r.update(check=True, note=join_notes(message("requested"), j.get("note")))
        rels.append(r)


def parent_unique(o, cols):
    a = kit_data("answers")
    want = sorted(str(c).lower() for c in cols)
    for k in o["keys"]:
        if sorted(str(c).lower() for c in k["columns"]) == want:
            return k["type"]
    for ix in o["indexes"]:
        if ix["unique"] and sorted(str(c).lower() for c in ix["columns"]) == want:
            return a["unique_index_type"]
    return None


def index_support(model, o, cols):
    if "indexes" not in model["kinds"]:
        return None
    want = sorted(str(c).lower() for c in cols)
    return any(sorted(str(c).lower() for c in ix["columns"][: len(want)]) == want for ix in o["indexes"])


def type_note(child, parent, r):
    for a, b in zip(r["from_columns"], r["to_columns"], strict=False):
        ca, cb = column_of(child, a), column_of(parent, b)
        if ca and cb and ca["type_class"] != cb["type_class"]:
            r["type_mismatch"] = True
            return message("type_mismatch", from_type=ca["data_type"], to_type=cb["data_type"])
    r["type_mismatch"] = False
    return None


def plan_check(r, model, asker, src, budget, spent):
    child, parent = model["objects"].get(r["from_object"]), model["objects"].get(r["to_object"])
    if child is None or parent is None:
        name = r["from_object"] if child is None else r["to_object"]
        r.update(status=outcomes()["skipped"], note=join_notes(r["note"], message("relationship_unknown", name=name)))
        return spent, []
    r["parent_unique"] = parent_unique(parent, r["to_columns"])
    r["index_support"] = index_support(model, parent, r["to_columns"])
    r["note"] = join_notes(r["note"], type_note(child, parent, r))
    if not asker.can_check() or not r["from_columns"]:
        r.update(status=outcomes()["not_checked"], note=join_notes(r["note"], src.get("not_checked_reason")))
        return spent, []
    dup = r["parent_unique"] is None and asker.can_dedupe()
    cb = None if child["is_view"] else child["bytes"]
    pb = None if parent["is_view"] else parent["bytes"]
    if cb is None or (dup and pb is None):
        r.update(
            status=outcomes()["skipped"], note=join_notes(r["note"], message("relationship_unsized", object=child["key"] if cb is None else parent["key"]))
        )
        return spent, []
    est = cb + (0 if r["index_support"] else (pb or 0)) + ((pb or 0) if dup else 0)
    r["est_bytes"] = est
    if est > budget["max_scan_bytes_per_source"]:
        r.update(status=outcomes()["skipped"], note=message("over_source", note=r["note"], cap=fmt_bytes(budget["max_scan_bytes_per_source"])))
        return spent, []
    if spent + est > budget["max_scan_bytes_total"]:
        r.update(status=outcomes()["skipped"], note=message("over_run", note=r["note"], cap=fmt_bytes(budget["max_scan_bytes_total"])))
        return spent, []
    r["status"] = outcomes()["planned"]
    asks = [("orphans", asker.orphans(child, r["from_columns"], parent, r["to_columns"]))]
    if dup:
        r["note"] = join_notes(r["note"], message("parent_not_unique"))
        asks.append(("duplicates", asker.duplicates(parent, r["to_columns"])))
    return spent + est, asks


def plan_relationships(model, req, asker, src, objs, spent):
    rels = []
    declared = declared_relationships(model, rels)
    requested_relationships(model, req, rels, declared)
    rank = {o["key"]: i for i, o in enumerate(objs, 1)}
    questions = []
    for r in sorted([r for r in rels if r["check"]], key=lambda r: (rank.get(r["from_object"], len(rank) + 1), r["number"])):
        spent, asks = plan_check(r, model, asker, src, req["budget"], spent)
        for i, (kind, q) in enumerate(asks):
            questions.append(
                new_question(
                    q,
                    question_name(kind, relationship=r["number"]),
                    kind,
                    object=r["from_object"] if kind == "orphans" else r["to_object"],
                    relationship=r["number"],
                    strategy="whole",
                    est_bytes=r["est_bytes"],
                    index_support=r["index_support"],
                    order=[2, rank.get(r["from_object"], 0), r["number"], i],
                )
            )
    return rels, questions, spent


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
        spent += e["est_bytes"] or 0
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
    rels, rel_questions, spent = plan_relationships(model, req, asker, src, objs, spent)
    return {"tables": tables, "relationships": rels, "questions": questions + rel_questions, "spent": spent, "asker": asker}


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
    out, spent, sep = [], plan["spent"], settings()["list_separator"]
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
            if spent + (e["est_bytes"] or 0) > budget["max_scan_bytes_total"]:
                q["skip"] = message("top_over_run", cap=fmt_bytes(budget["max_scan_bytes_total"]))
            else:
                spent += e["est_bytes"] or 0
            out.append(q)
    return out


def read_answers(engine, run_id, questions, present):
    folder, separator = answers_folder(run_id), settings()["layout"]["separator"]
    out, parquet = {}, {}
    for q in questions:
        name = answer_file(q)
        if name not in present:
            continue
        if q["answer"] == "parquet":
            parquet.setdefault(q["kind"], []).append(q)
        else:
            text = engine.read_text(folder + separator + name)
            out[q["name"]] = json.loads(text) if q["answer"] == "json" else text
    for qs in parquet.values():
        paths = {q["name"]: folder + separator + answer_file(q) for q in qs}
        rows = engine.read_rows_many(list(paths.values()))
        for n, p in paths.items():
            out[n] = rows.get(p) or []
    return out


def measure_triples(q, answer, src):
    if q["answer"] == "json":
        records = answer.get(src["aggregate"]["result_list"]) if isinstance(answer, dict) else answer
        record = (records or [{}])[0]
        return [(col, measure, record.get(alias)) for alias, (col, measure) in q["aliases"].items()]
    return [(r["column_name"], r["measure"], r["value"]) for r in answer_rows(answer, "measures")]


def absorb(measured, questions, answers, empty, src):
    rows_measure = kit_data("answers")["rows_measure"]
    for q in questions:
        if q["kind"] in ("orphans", "duplicates"):
            target = measured["relationships"].setdefault(q["relationship"], {"failed": []})
        else:
            target = measured["tables"].setdefault(q["object"], {"rows": None, "row_count": None, "columns": {}, "top": {}, "failed": []})
        if q["name"] in empty:
            target["failed"].append(q["name"])
            continue
        a = answers.get(q["name"])
        if a is None:
            continue
        if q["kind"] == "measures":
            for col, measure, value in measure_triples(q, a, src):
                if measure == rows_measure:
                    target["rows"] = as_int(value)
                else:
                    target["columns"].setdefault(col, {})[measure] = value
        elif q["kind"] == "row_count":
            target["row_count"] = as_int(a) if isinstance(a, str) else next((as_int(r["row_count"]) for r in answer_rows(a, "row_count")), None)
        elif q["kind"] == "top_values":
            rows = answer_rows(a, "top_values")
            for name in q["columns"]:
                target["top"][name] = [[as_text(r["value"], "top_value"), as_int(r["frequency"])] for r in rows if r["column_name"] == name]
        elif q["kind"] == "orphans":
            target["orphan_rows"] = next((as_int(r["orphan_rows"]) for r in answer_rows(a, "orphans")), None)
        elif q["kind"] == "duplicates":
            for r in answer_rows(a, "duplicates")[:1]:
                target["duplicate_keys"], target["duplicate_rows"] = as_int(r["duplicate_keys"]), as_int(r["duplicate_rows"])


def run_view(engine, req, setup, meta, present, asked, empty):
    run_id, src = req["run_id"], setup["src"]
    got = read_answers(engine, run_id, [q for q in meta if q["name"] in asked], present)
    answers = {q["kind"]: ([] if q["name"] in empty else got[q["name"]]) for q in meta if q["name"] in got or q["name"] in empty}
    model = build_model(src, answers)
    plan = make_plan(model, setup, req)
    measured = {"tables": {}, "relationships": {}}
    done = [q for q in plan["questions"] if q["name"] in asked]
    absorb(measured, done, read_answers(engine, run_id, done, present), empty, src)
    tops = top_value_questions(plan, model, measured, setup, req)
    done = [q for q in tops if q["name"] in asked]
    absorb(measured, done, read_answers(engine, run_id, done, present), empty, src)
    return {"setup": setup, "model": model, "plan": plan, "measured": measured, "tops": tops, "known": meta + plan["questions"] + tops}


def cut_batch(questions, budget):
    batch, size = [], len(json.dumps([]).encode())
    for q in questions:
        item = len(json.dumps(pipeline_item(q), ensure_ascii=False, separators=(",", ":")).encode()) + 1
        if batch and (len(batch) >= budget["batch_max_questions"] or size + item > budget["batch_max_bytes"]):
            break
        batch.append(q)
        size += item
    return batch


def state_sets(state):
    return set(state["asked"]), set(state["empty"])


def question_status(q, sets, present):
    asked, empty = sets
    if q["skip"]:
        return "skipped"
    if q["name"] not in asked:
        return "planned"
    if q["name"] in empty:
        return "empty"
    if answer_file(q) in present:
        return "answered"
    return "asked"


def status_doc(state, known, present):
    live, sets = [q for q in known if not q["skip"]], state_sets(state)
    statuses = [question_status(q, sets, present) for q in live]
    answered = sum(1 for s in statuses if s in ("answered", "empty"))
    return {
        "run_id": state["run_id"],
        "stage": state["stage"],
        "questions": {"planned": len(live), "asked": sum(1 for s in statuses if s != "planned"), "answered": answered, "remaining": len(live) - answered},
        "done": state["stage"] == "done",
    }


def save_state(engine, state, known, present):
    put_json(engine, run_file(state["run_id"], "state"), state)
    return json.dumps(status_doc(state, known, present), separators=(",", ":"))


def table_row(o, e, t, setup, stage):
    if t.get("row_count") is not None:
        rows_total = t["row_count"]
    elif e["strategy"] == "whole" and t.get("rows") is not None:
        rows_total = t["rows"]
    else:
        rows_total = o["row_count"]
    failed = t.get("failed") or []
    status = "skipped" if e["strategy"] == "skip" else "planned" if stage == "planned" else "failed" if failed else "ok"
    return {
        "source": o["key"],
        "item": o["key"],
        "schema_name": o["schema"],
        "object_name": o["name"],
        "location": setup["name"],
        "format": settings()["source_format"],
        "status": status,
        "error": message("empty_answer", name=failed[0]) if failed and status == "failed" else None,
        "rows_total": rows_total,
        "rows_profiled": t.get("rows"),
        "sampled": e["strategy"] in ("sample", "capped"),
        "size_bytes": None if o["is_view"] else o["bytes"],
        "size_method": setup["src"]["sizing"],
        "strategy": e["strategy"],
        "est_scan_bytes": e["est_bytes"],
        "plan_note": join_notes(e["note"], e["measure_note"]),
    }


def column_note(e, t, used, stage):
    if e["strategy"] == "skip":
        return message("table_skipped", note=e["note"])
    if not e["measurable"]:
        return e["measure_note"]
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
    elif cover.get("distinct") == cat and rows_total is not None:
        distinct, exact = rows_total, True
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
    if status == outcomes()["planned"] and stage == "done":
        status = outcomes()["failed"] if m.get("failed") else outcomes()["checked"]
    sep, orphans = settings()["list_separator"], m.get("orphan_rows")
    child, parent = key_column(columns, r["from_object"], r["from_columns"]), key_column(columns, r["to_object"], r["to_columns"])
    rows = (tables.get(r["from_object"]) or {}).get("rows_total")
    whole = child is not None and not (tables.get(r["from_object"]) or {}).get("sampled") and child["nulls"] is not None and rows is not None
    with_key = rows - child["nulls"] if whole and orphans is not None else None
    note = r["note"] if with_key is not None or orphans is None else join_notes(r["note"], message("keyed_rows_unknown", orphans=orphans))
    return {
        "from_source": r["from_object"],
        "from_columns": sep.join(r["from_columns"]),
        "to_source": r["to_object"],
        "to_columns": sep.join(r["to_columns"]),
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


def run_status(stage, tables):
    states = {t["status"] for t in tables}
    if stage == "planned":
        return "planned"
    if "failed" in states:
        return "partial" if states - {"failed"} else "failed"
    return "ok"


def planned_questions(view):
    plan = view["plan"]
    requested = {r["number"] for r in plan["relationships"] if r["origin"] != origins()["declared"] and r["status"] == outcomes()["planned"]}
    tables = [e for e in plan["tables"] if e["strategy"] not in ("skip", "service")]
    live = [q for q in plan["questions"] if not q["skip"] and q["relationship"] not in requested]
    return {"by_kind": count_by(live, "kind"), "top_values_at_most": len(tables) if plan["asker"].can_top() else 0, "est_scan_bytes": plan["spent"]}


def source_rows(state, view):
    stage, model, plan, measured = state["stage"], view["model"], view["plan"], view["measured"]
    rows = {"tables": [], "columns": [], "keys": [], "relationships": [], "values": []}
    for e in plan["tables"]:
        o = model["objects"][e["object"]]
        t = measured["tables"].get(o["key"]) or {}
        trow = table_row(o, e, t, view["setup"], stage)
        rows["tables"].append(trow)
        rows["columns"] += [source_column_row(o, c, e, t, trow["rows_total"], stage) for c in o["columns"]]
        rows["values"] += [v for c in o["columns"] for v in value_rows(o, c, e, t)]
        rows["keys"] += key_rows(o)
    tables = {row["source"]: row for row in rows["tables"]}
    columns = {(row["source"], row["column_name"]): row for row in rows["columns"]}
    rows["relationships"] = [relationship_row(r, measured, tables, columns, stage) for r in plan["relationships"]]
    return rows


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
    rows = source_rows(state, view)
    head = source_head(req, state, view, present, run_status(state["stage"], rows["tables"]))
    if state["stage"] != "done" or head["status"] == settings()["statuses"]["failed"]:
        return put_json(engine, run_file(req["run_id"], "result"), dict(head, **rows))
    return store_profile(engine, req["store"], rows, head["status"], lambda held: put_json(engine, run_file(req["run_id"], "result"), dict(head, **held)))


def reuse_stored(engine, req):
    held, skipped = stored_profile(engine, req["store"])
    if held is None:
        return skipped, None
    head = {"run_id": req["run_id"], "request_file": request_file, "status": held["stored"]["status"], "route": settings()["source_route"]}
    put_json(engine, run_file(req["run_id"], "result"), dict(head, **held, skipped=skipped))
    put_json(engine, run_file(req["run_id"], "next"), [])
    return skipped, json.dumps(head, separators=(",", ":"))


def send_batch(engine, req, setup, state, batch, view, present):
    run_id = req["run_id"]
    state["batch"] += 1
    for q in batch:
        state["batch_of"][q["name"]] = state["batch"]
    state["asked"] += [q["name"] for q in batch]
    state["pending"] = [q["name"] for q in batch]
    put_json(engine, run_file(run_id, "next"), [pipeline_item(q) for q in batch])
    if view is None:
        return save_state(engine, state, batch, present)
    state["stage"] = "measure"
    return save_state(engine, state, view["known"], present)


def resend(engine, req, state, missing, view, present):
    keep = set(missing)
    pending = [pipeline_item(q) for q in view["known"] if q["name"] in keep]
    put_json(engine, run_file(req["run_id"], "next"), pending)
    state["pending"] = [x["name"] for x in pending]
    return save_state(engine, state, view["known"], present)


def finish(engine, req, state, view, present, stage):
    state["stage"], state["pending"] = stage, []
    write_result(engine, req, state, view, present)
    put_json(engine, run_file(req["run_id"], "next"), [])
    return save_state(engine, state, view["known"], present)


def source_step(engine, req, pipeline_round):
    setup = source_setup(req)
    check_store(req["store"])
    run_id, budget = req["run_id"], req["budget"]
    meta = metadata_questions(questions_for(setup["src"], budget, req["options"]))
    state = read_json(engine, run_file(run_id, "state"))
    if state is None:
        skipped, reused = reuse_stored(engine, req) if budget["size_only"] and not req["refresh"] else ([], None)
        if reused is not None:
            return reused
        state = {"run_id": run_id, "stage": "metadata", "started_utc": now_utc(), "batch": 0, "asked": [], "pending": [], "empty": [], "batch_of": {}}
        state["skipped"] = skipped
        return send_batch(engine, req, setup, state, meta, None, set())
    if state["stage"] == "done":
        put_json(engine, run_file(run_id, "next"), [])
        return json.dumps({"run_id": run_id, "stage": state["stage"]}, separators=(",", ":"))
    present = set(engine.list_files(answers_folder(run_id)))
    asked, empty = set(state["asked"]), set(state["empty"])
    view = run_view(engine, req, setup, meta, present, asked, empty)
    if budget["size_only"] and state["stage"] == "measure":
        put_json(engine, run_file(run_id, "next"), [])
        write_result(engine, req, state, view, present)
        return json.dumps(status_doc(state, view["known"], present), separators=(",", ":"))
    files = {q["name"]: answer_file(q) for q in view["known"]}
    missing = [n for n in state["pending"] if files.get(n) not in present]
    if missing and not pipeline_round:
        return resend(engine, req, state, missing, view, present)
    if missing:
        state["empty"] = sorted(empty | set(missing))
        view = run_view(engine, req, setup, meta, present, asked, set(state["empty"]))
    state["pending"] = []
    if state["stage"] in ("metadata", "planned") and budget["size_only"]:
        return finish(engine, req, state, view, present, "planned")
    remaining = [q for q in sorted(view["plan"]["questions"] + view["tops"], key=lambda q: q["order"]) if q["name"] not in asked and not q["skip"]]
    if remaining:
        return send_batch(engine, req, setup, state, cut_batch(remaining, budget), view, present)
    return finish(engine, req, state, view, present, "done")
