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


def result_rows(answer, kind):
    required = set(kit_data("answers")["kinds"][kind])
    if not isinstance(answer, list):
        return None
    rows = []
    for record in answer:
        if not isinstance(record, dict):
            return None
        row = {str(key).lower(): value for key, value in record.items()}
        if len(row) != len(record) or not required <= row.keys():
            return None
        rows.append(row)
    return rows


def measure_triples(q, answer, src):
    if q["answer"] == "json":
        records = answer.get(src["aggregate"]["result_list"]) if isinstance(answer, dict) else answer
        if not isinstance(records, list) or len(records) != 1 or not isinstance(records[0], dict) or not q["aliases"].keys() <= records[0].keys():
            return []
        return [(col, measure, records[0][alias]) for alias, (col, measure) in q["aliases"].items()]
    rows = result_rows(answer, "measures")
    return [(r["column_name"] or "", r["measure"], r["value"]) for r in rows or []]


def count_answer(value):
    text = str(value).strip().lstrip(settings()["strip_chars"]).strip()
    return int(text) if text.isascii() and text.isdecimal() else None


def scalar_count(answer, kind, field):
    rows = result_rows(answer, kind)
    return count_answer(rows[0][field]) if rows is not None and len(rows) == 1 else None


def observed_nonnull(measures):
    counts = kit_data("answers")["measure_counts"]["table_rows"]
    return next((count_answer(measures[key]) for key in counts if key in measures), None)


def measured_columns(target, triples, question):
    rules = kit_data("answers")
    counts = rules["measure_counts"]
    rows = target["rows"]
    incoming = {}
    for col, measure, value in triples:
        if measure == rules["rows_measure"]:
            rows = count_answer(value)
        else:
            incoming.setdefault(col, {})[measure] = value
    for col, given in incoming.items():
        combined = {**target["columns"].get(col, {}), **given}
        nonnull = observed_nonnull(combined)
        if nonnull is not None and any(count_answer(combined[m]) != nonnull for m in counts["table_rows"] if m in combined):
            target["incomplete"] = question
            return
        for metric, value in combined.items():
            maximum = None
            if metric in counts["table_rows"]:
                maximum = rows
            elif metric in counts["nonnull_rows"] or metric.startswith(rules["cast_prefix"]):
                maximum = nonnull if nonnull is not None else rows
            elif metric in counts["length"]:
                if value is None:
                    continue
            elif metric not in counts["estimate"]:
                continue
            n = count_answer(value)
            if n is None or (maximum is not None and n > maximum):
                target["incomplete"] = question
                return
    target["rows"] = rows
    for col, given in incoming.items():
        target["columns"].setdefault(col, {}).update(given)


def top_frequencies(answer, columns, table):
    rows = result_rows(answer, "top_values")
    if rows is None:
        return None
    frequencies = {name: {} for name in columns}
    for row in rows:
        name, value, n = row["column_name"], row["value"], count_answer(row["frequency"])
        if not isinstance(name, str) or name not in frequencies or not n or isinstance(value, (list, dict)) or value in frequencies[name]:
            return None
        frequencies[name][value] = n
    population = table["rows"]
    for name, groups in frequencies.items():
        nonnull = observed_nonnull(table.get("columns", {}).get(name, {}))
        total, nulls = sum(groups.values()), groups.get(None, 0)
        if population is not None and total > population:
            return None
        if nonnull is not None and (total - nulls > nonnull or (population is not None and nulls > population - nonnull)):
            return None
    return {name: [[as_text(value, "top_value"), n] for value, n in groups.items()] for name, groups in frequencies.items()}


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
            target["failed"].append(q["name"])
            continue
        if q["kind"] == "measures":
            triples = measure_triples(q, a, src)
            expected = {tuple(pair) for pair in q["expected"]}
            if (
                len(triples) != len(expected)
                or any(not isinstance(col, str) or not isinstance(measure, str) for col, measure, _ in triples)
                or {(col, measure) for col, measure, _ in triples} != expected
                or any(measure == rows_measure and count_answer(value) is None for _, measure, value in triples)
            ):
                target["incomplete"] = q["name"]
                continue
            measured_columns(target, triples, q["name"])
        elif q["kind"] == "row_count":
            target["row_count"] = count_answer(a) if q["answer"] == "text" else scalar_count(a, "row_count", "row_count")
            if target["row_count"] is None:
                target["incomplete"] = q["name"]
        elif q["kind"] == "top_values":
            groups = top_frequencies(a, q["columns"], target)
            if groups is None:
                target["incomplete"] = q["name"]
            else:
                target["top"].update(groups)
        elif q["kind"] in ("orphans", "duplicates"):
            field = kit_data("answers")["kinds"][q["kind"]][0]
            target[field] = scalar_count(a, q["kind"], field)
            if target[field] is None:
                target["failed"].append(q["name"])


def run_view(engine, req, setup, meta, present, asked, empty):
    run_id, src = req["run_id"], setup["src"]
    got = read_answers(engine, run_id, [q for q in meta if q["name"] in asked], present)
    answers = {q["kind"]: got[q["name"]] for q in meta if q["name"] in got}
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
