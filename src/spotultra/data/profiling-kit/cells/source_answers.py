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
                target["duplicate_keys"] = as_int(r["duplicate_keys"])


def run_view(engine, req, setup, meta, present, asked, empty):
    run_id, src = req["run_id"], setup["src"]
    got = read_answers(engine, run_id, [q for q in meta if q["name"] in asked], present)
    answers = {q["kind"]: ([] if q["name"] in empty else got[q["name"]]) for q in meta if q["name"] in got or q["name"] in empty}
    model = build_model(src, answers)
    plan = make_plan(model, setup, req)
    measured = {"tables": {}, "relationships": {}}
    done = [q for q in plan["questions"] if q["name"] in asked]
    absorb(measured, done, read_answers(engine, run_id, done, present), empty, src)
    tops = (
        top_value_questions(plan, model, measured, setup, req)
        if all(q["skip"] or (q["name"] in asked and (answer_file(q) in present or q["name"] in empty)) for q in plan["questions"])
        else []
    )
    done = [q for q in tops if q["name"] in asked]
    absorb(measured, done, read_answers(engine, run_id, done, present), empty, src)
    return {"setup": setup, "model": model, "plan": plan, "measured": measured, "tops": tops, "known": meta + plan["questions"] + tops}
