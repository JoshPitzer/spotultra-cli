def legacy_inventory_matches(engine, req, held):
    record = held["stored"]
    if record["status"] != settings()["statuses"]["ok"]:
        return False
    source = req["source"]["resolved"]
    first = kit_data("answers")["catalog_questions"][source["style"]][0]
    question = next(q for q in metadata_questions(questions_for(source, req["budget"], req["options"])) if q["kind"] == first)
    expected = {(r["schema_name"], r["object_name"]) for r in held["tables"]}
    folder = run_folder("").rstrip(settings()["layout"]["separator"])
    runs, _ = listed(engine, folder)
    for run in runs:
        if not run.startswith(record["connection"]):
            continue
        try:
            result = read_json(engine, run_file(run, "result")) or {}
            if result.get("stage") != settings()["source_done_stage"] or result.get("status") != record["status"] or result.get("run_id") != run:
                continue
            original = result.get("stored") or {}
            if any(original.get(k) != record[k] for k in ("connection", "refreshed_utc", "contents")):
                continue
            present = set(engine.list_files(answers_folder(run)))
            answers = read_answers(engine, run, [question], present)
            if question["name"] not in answers:
                continue
            model = build_model(source, {first: answers[question["name"]]})
            return expected == {(o["schema"], o["name"]) for o in model["objects"].values()}
        except Exception:
            continue
    return False


def reusable_inventory(engine, req, held):
    proof = settings()["inventory_provenance"]
    if "protocol_signature" in req["store"]:
        return held["stored"].get(proof["field"]) == proof["opaque"] and all(row["source"] == row["object_name"] for row in held["tables"])
    for row in held.get("tables", []):
        if row.get("object_name") is None or row["source"] != object_key(row.get("schema_name"), row["object_name"]):
            return False
    version = held["stored"].get(proof["field"])
    if version is None:
        return "tables" in held and legacy_inventory_matches(engine, req, held)
    return version == proof["current"]
