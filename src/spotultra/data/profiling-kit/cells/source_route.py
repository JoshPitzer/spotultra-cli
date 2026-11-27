def cut_batch(questions, budget):
    batch, size = [], len(json.dumps([]).encode())
    for q in questions:
        item = len(json.dumps(pipeline_item(q), ensure_ascii=False, separators=(",", ":")).encode()) + bool(batch)
        if len(batch) >= budget["batch_max_questions"] or size + item > budget["batch_max_bytes"]:
            if not batch:
                raise ValueError(message("batch_limit", name=q["name"]))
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


def reuse_stored(engine, req):
    held, skipped = stored_profile(engine, req["store"])
    if held is None:
        return skipped, None
    head = {"run_id": req["run_id"], "request_file": request_file, "status": held["stored"]["status"], "route": settings()["source_route"]}
    put_json(engine, run_file(req["run_id"], "result"), dict(head, **held, skipped=skipped))
    put_json(engine, run_file(req["run_id"], "next"), [])
    return skipped, json.dumps(head, separators=(",", ":"))


def queue_batch(engine, state, batch, known, present):
    run_id = state["run_id"]
    state["pending"] = [q["name"] for q in batch]
    put_json(engine, run_file(run_id, "next"), [pipeline_item(q) for q in batch])
    progress = status_doc(state, known, present)
    put_json(engine, run_file(run_id, "result"), dict(progress, request_file=request_file))
    return save_state(engine, state, known, present)


def send_batch(engine, req, state, remaining, known, present):
    batch = cut_batch(remaining, req["budget"])
    state["asked"] += [q["name"] for q in batch]
    return queue_batch(engine, state, batch, known, present)


def finish_source(engine, req, state, view, present, stage):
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
        state = {"run_id": run_id, "stage": "metadata", "asked": [], "pending": [], "empty": []}
        state["skipped"] = skipped
        return send_batch(engine, req, state, meta, meta, set())
    if state["stage"] == "done":
        put_json(engine, run_file(run_id, "next"), [])
        return json.dumps({"run_id": run_id, "stage": state["stage"]}, separators=(",", ":"))
    present = set(engine.list_files(answers_folder(run_id)))
    asked, empty = set(state["asked"]), set(state["empty"])
    view = None
    if state["stage"] == "metadata":
        known = meta
    else:
        view = run_view(engine, req, setup, meta, present, asked, empty)
        known = view["known"]
        if budget["size_only"] and state["stage"] == "measure":
            put_json(engine, run_file(run_id, "next"), [])
            write_result(engine, req, state, view, present)
            return json.dumps(status_doc(state, known, present), separators=(",", ":"))
    missing = [q for q in known if q["name"] in state["pending"] and answer_file(q) not in present]
    if missing and not pipeline_round:
        return queue_batch(engine, state, missing, known, present)
    if missing:
        empty.update(q["name"] for q in missing)
        state["empty"] = sorted(empty)
    state["pending"] = []
    more_meta = [q for q in meta if q["name"] not in asked]
    if more_meta:
        return send_batch(engine, req, state, more_meta, meta, present)
    if view is None or missing:
        view = run_view(engine, req, setup, meta, present, asked, empty)
    if state["stage"] in ("metadata", "planned") and budget["size_only"]:
        return finish_source(engine, req, state, view, present, "planned")
    remaining = [q for q in sorted(view["plan"]["questions"] + view["tops"], key=lambda q: q["order"]) if q["name"] not in asked and not q["skip"]]
    if remaining:
        state["stage"] = "measure"
        return send_batch(engine, req, state, remaining, view["known"], present)
    return finish_source(engine, req, state, view, present, "done")
