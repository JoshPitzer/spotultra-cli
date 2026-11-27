import hashlib


def protocol_signature(document):
    return hashlib.sha256(json.dumps(document, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def protocol_count_requested(item, req):
    return item["countable"] and (req["source"]["resolved"]["count"]["kind"] != "measured" or req["budget"]["exact_row_count"])


def protocol_result(engine, req, state, stage, status):
    tables, columns = [], []
    src = req["source"]["resolved"]
    for item in state["objects"].values():
        identity = item["id"]
        supported = item["countable"]
        kind = src["count"]["kind"] if supported else "unavailable"
        if supported and not protocol_count_requested(item, req):
            kind = "disabled"
        tables.append(
            {
                "source": identity,
                "item": identity,
                "object_name": identity,
                "format": src["style"],
                "status": "planned" if stage == "planned" else "ok",
                "location": req["source"]["name"],
                "rows_total": item.get("count"),
                "strategy": kind,
                "sampled": False,
                "plan_note": src["projection"],
                "size_method": src["style"],
            }
        )
        for ordinal, (name, typ) in enumerate(item["fields"].items(), 1):
            columns.append({"source": identity, "ordinal": ordinal, "column_name": name, "data_type": typ, "measure_source": "declared"})
    rows = {"tables": tables, "columns": columns, "keys": [], "relationships": [], "values": []}
    head = {
        "run_id": req["run_id"],
        "stage": stage,
        "status": status,
        "route": settings()["source_route"],
        "request_file": request_file,
        "questions": {"answered": state["answered"]},
        "measure_pass": {"by_kind": {"row_count": sum(protocol_count_requested(o, req) for o in state["objects"].values())}},
    }
    if stage == "planned":
        head["protocol_plan"] = {"access": src["access"], "inventory_bytes": state["bytes"], "remaining_bytes": protocol_budget(req) - state["bytes"]}
    if state.get("error"):
        head["protocol_error"] = state["error"]

    def report(content):
        return put_json(engine, run_file(req["run_id"], "result"), dict(head, **content))

    if stage == settings()["source_done_stage"]:
        proof = settings()["inventory_provenance"]
        provenance = {"protocol_signature": req["store"]["protocol_signature"]}
        if state["plan_ready"]:
            provenance[proof["field"]] = proof["opaque"]
            head.update(provenance)
        store_profile(engine, req["store"], rows, status, report, provenance)
    else:
        report(rows)
    put_json(engine, run_file(req["run_id"], "next"), [])
    put_json(engine, run_file(req["run_id"], "state"), state)
    return json.dumps(head)


def protocol_budget(req):
    return min(settings()["protocol_limits"]["total_bytes"], req["budget"]["max_scan_bytes_per_source"], req["budget"]["max_scan_bytes_total"])


def protocol_queue(engine, req, state, kind, specs):
    if state["bytes"] >= protocol_budget(req):
        state.update(stage=settings()["source_done_stage"], error=message("protocol_incomplete"), pending=[])
        return protocol_result(engine, req, state, state["stage"], "partial")
    questions = []
    for pos, (identity, (path, query)) in enumerate(specs, state["answered"]):
        questions.append(new_question({"path": path, "query": query, "answer": "text"}, f"{kind}_{pos}", kind, object=identity))
    remaining = protocol_budget(req) - state["bytes"]
    slots = max(1, remaining // settings()["protocol_limits"]["reply_bytes"])
    batch = cut_batch(questions[:slots], req["budget"])
    state["pending"] = batch
    put_json(engine, run_file(req["run_id"], "next"), [pipeline_item(q) for q in batch])
    head = {"run_id": req["run_id"], "request_file": request_file, "stage": state["stage"], "questions": {"answered": state["answered"]}}
    put_json(engine, run_file(req["run_id"], "result"), head)
    put_json(engine, run_file(req["run_id"], "state"), state)
    return json.dumps(head)


def protocol_absorb(engine, req, state, src):
    limits = settings()["protocol_limits"]
    for q in state["pending"]:
        rel = in_folder(answers_folder(req["run_id"]), answer_file(q))
        remaining = protocol_budget(req) - state["bytes"]
        limit = min(limits["reply_bytes"], remaining)
        if limit <= 0:
            raise ValueError(message("protocol_budget"))
        raw = engine.protocol_reply(rel, limit)
        if not isinstance(raw, str) or len(raw.encode()) > limit:
            raise ValueError(message("protocol_reply_bound"))
        state["bytes"] += len(raw.encode())
        reply = json.loads(raw, object_pairs_hook=protocol_members)
        if q["kind"] == "inventory":
            spec = src["metadata"]
            for obj in protocol_objects(reply, spec, src.get("count", {})):
                if obj["id"] in state["objects"]:
                    raise ValueError(message("protocol_duplicate_object"))
                if len(state["objects"]) >= min(req["budget"]["max_rows_profiled"], limits["objects"]):
                    raise ValueError(message("protocol_object_limit"))
                if state["field_count"] + len(obj["fields"]) > limits["fields"]:
                    raise ValueError(message("protocol_field_limit"))
                state["field_count"] += len(obj["fields"])
                state["objects"][obj["id"]] = obj
            paging = spec.get("paging")
            cursor = None
            if paging:
                try:
                    cursor = protocol_select(reply, paging["cursor"])
                except KeyError:
                    if not paging["missing_is_end"]:
                        raise
            if cursor is None:
                state["stage"] = "planned"
            else:
                protocol_text(cursor)
                if cursor in state["cursors"] or len(state["cursors"]) + 1 >= limits["pages"]:
                    raise ValueError(message("protocol_page_limit"))
                state["cursors"].append(cursor)
        else:
            count = protocol_select(reply, src["count"]["value"])
            if type(count) is not int or count < 0 or count > limits["max_count"]:
                raise ValueError(message("protocol_count"))
            state["objects"][q["object"]]["count"] = count
        state["answered"] += 1
    state["pending"] = []


def protocol_step(engine, req, pipeline_round):
    rid, src = req["run_id"], req["source"]["resolved"]
    check_store(req["store"])
    req["store"]["protocol_signature"] = protocol_signature([src, req["store"]["details"], req["store"]["contents"], req["budget"]["exact_row_count"]])
    limits = {key: value for key, value in req["budget"].items() if key != "size_only"}
    signature = protocol_signature([req["source"], req["store"], req["lakehouse"], limits, req["options"], req["joins"]])
    state = read_json(engine, run_file(rid, "state"))
    if state is None:
        if not req["budget"]["size_only"]:
            raise ValueError(message("protocol_plan_required"))
        if req["budget"]["size_only"] and not req["refresh"]:
            _, reused = reuse_stored(engine, req)
            if reused is not None:
                return reused
        state = {
            "signature": signature,
            "plan_ready": False,
            "objects": {},
            "cursors": [],
            "answered": 0,
            "bytes": 0,
            "field_count": 0,
            "pending": [],
            "stage": settings()["metadata_stage"],
        }
    if state["signature"] != signature or (not req["budget"]["size_only"] and not state["plan_ready"]):
        raise ValueError(message("protocol_plan_required"))
    if state["stage"] == settings()["source_done_stage"]:
        return json.dumps({"run_id": rid, "stage": state["stage"]})
    if state["pending"]:
        if not pipeline_round:
            put_json(engine, run_file(rid, "next"), [pipeline_item(q) for q in state["pending"]])
            return json.dumps({"run_id": rid, "stage": state["stage"]})
        try:
            protocol_absorb(engine, req, state, src)
        except (KeyError, TypeError, ValueError, RecursionError, OSError):
            state.update(stage=settings()["source_done_stage"], error=message("protocol_incomplete"), pending=[])
            return protocol_result(engine, req, state, state["stage"], "partial")
    if state["stage"] == settings()["metadata_stage"]:
        spec = src["metadata"]
        cursor = state["cursors"][-1] if state["cursors"] else None
        target = protocol_request(spec["request"], cursor=cursor, parameter=spec.get("paging", {}).get("parameter"))
        return protocol_queue(engine, req, state, "inventory", [(None, target)])
    if req["budget"]["size_only"]:
        state["plan_ready"] = True
        return protocol_result(engine, req, state, "planned", "planned")
    counts = [
        (o["id"], protocol_request(src["count"]["request"], o["id"]))
        for o in state["objects"].values()
        if protocol_count_requested(o, req) and "count" not in o
    ]
    if counts:
        state["stage"] = "measure"
        return protocol_queue(engine, req, state, "row_count", counts)
    state["stage"] = settings()["source_done_stage"]
    return protocol_result(engine, req, state, state["stage"], "ok")
