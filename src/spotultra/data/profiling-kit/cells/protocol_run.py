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
    if "adapter_runtime" in state:
        head["adapter_runtime"] = state["adapter_runtime"]
    if stage == "planned":
        head["protocol_plan"] = {"access": src["access"], "inventory_bytes": state["bytes"], "remaining_bytes": protocol_budget(req) - state["bytes"]}
        head["protocol_plan"]["method"] = src.get("methods", {}).get("row_count", "GET")
    if state.get("error"):
        head["protocol_error"] = state["error"]

    def report(content):
        return put_json(engine, run_file(req["run_id"], "result"), dict(head, **content))

    if stage == settings()["source_done_stage"]:
        proof = settings()["inventory_provenance"]
        provenance = {"protocol_signature": req["store"]["protocol_signature"]}
        if "adapter_runtime" in state:
            provenance["adapter_runtime"] = state["adapter_runtime"]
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


def protocol_partial(engine, req, state, reason="protocol_incomplete"):
    state.update(stage=settings()["source_done_stage"], error=message(reason), pending=[])
    return protocol_result(engine, req, state, state["stage"], "partial")


def protocol_question(req, kind, pos, identity, target):
    answer = "parquet" if req["source"]["resolved"]["sink"] == "parquet" else "text"
    payload = {"wire_fields": target} if "binding_phase" in target else target
    return new_question(dict(payload, answer=answer), f"{kind}_{pos}", kind, object=identity)


def protocol_queue(engine, req, state, kind, specs):
    remaining = protocol_budget(req) - state["bytes"]
    if remaining <= 0:
        return protocol_partial(engine, req, state)
    slots = max(1, remaining // settings()["protocol_limits"]["reply_bytes"])
    questions = [protocol_question(req, kind, pos, identity, target) for pos, (identity, target) in enumerate(specs[:slots], state["answered"])]
    try:
        batch = cut_batch(questions, req["budget"])
    except ValueError:
        return protocol_partial(engine, req, state, "protocol_batch_incomplete")
    state["pending"] = batch
    put_json(engine, run_file(req["run_id"], "next"), [pipeline_item(q) for q in batch])
    head = {"run_id": req["run_id"], "request_file": request_file, "stage": state["stage"], "questions": {"answered": state["answered"]}}
    if "adapter_runtime" in state:
        head["adapter_runtime"] = state["adapter_runtime"]
    put_json(engine, run_file(req["run_id"], "result"), head)
    put_json(engine, run_file(req["run_id"], "state"), state)
    return json.dumps(head)


def protocol_absorb(engine, req, state, src, adapter):
    limits = settings()["protocol_limits"]
    for q in state["pending"]:
        rel = in_folder(answers_folder(req["run_id"]), answer_file(q))
        remaining = protocol_budget(req) - state["bytes"]
        limit = min(limits["reply_bytes"], remaining)
        if limit <= 0:
            raise ValueError(message("protocol_budget"))
        raw = engine.protocol_bytes(rel, limit) if adapter else engine.protocol_reply(rel, limit)
        if isinstance(raw, str):
            raw = raw.encode()
        if not isinstance(raw, bytes) or len(raw) > limit:
            raise ValueError(message("protocol_reply_bound"))
        state["bytes"] += len(raw)
        if q["kind"] == "inventory":
            objects, cursor = protocol_inventory(raw, src, adapter)
            for obj in objects:
                protocol_object(obj)
                if obj["id"] in state["objects"]:
                    raise ValueError(message("protocol_duplicate_object"))
                if len(state["objects"]) >= min(req["budget"]["max_rows_profiled"], limits["objects"]):
                    raise ValueError(message("protocol_object_limit"))
                if state["field_count"] + len(obj["fields"]) > limits["fields"]:
                    raise ValueError(message("protocol_field_limit"))
                state["field_count"] += len(obj["fields"])
                state["objects"][obj["id"]] = obj
            if cursor is None:
                state["stage"] = "planned"
            else:
                protocol_text(cursor)
                if cursor in state["cursors"] or len(state["cursors"]) + 1 >= limits["pages"]:
                    raise ValueError(message("protocol_page_limit"))
                state["cursors"].append(cursor)
        else:
            count = (
                adapter.count(src["options"], raw) if adapter else protocol_select(json.loads(raw, object_pairs_hook=protocol_members), src["count"]["value"])
            )
            if type(count) is not int or count < 0 or count > limits["max_count"]:
                raise ValueError(message("protocol_count"))
            state["objects"][q["object"]]["count"] = count
        state["answered"] += 1
    state["pending"] = []


def protocol_step(engine, req, pipeline_round):
    rid, src = req["run_id"], req["source"]["resolved"]
    adapter, observed = protocol_adapter(src)
    check_store(req["store"])
    req["store"]["protocol_signature"] = protocol_signature([src, req["store"]["details"], req["store"]["contents"], req["budget"]["exact_row_count"]])
    limits = {key: value for key, value in req["budget"].items() if key != "size_only"}
    signature = protocol_signature([req["source"], req["store"], req["lakehouse"], limits, req["options"], req["joins"]])
    state = read_json(engine, run_file(rid, "state"))
    if state is None:
        if not req["budget"]["size_only"]:
            raise ValueError(message("protocol_plan_required"))
        if req["budget"]["size_only"] and not req["refresh"]:
            _, reused = reuse_stored(engine, req, observed)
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
    if observed:
        state["adapter_runtime"] = observed
    if state["signature"] != signature or (not req["budget"]["size_only"] and not state["plan_ready"]):
        raise ValueError(message("protocol_plan_required"))
    if state["stage"] == settings()["source_done_stage"]:
        return json.dumps({"run_id": rid, "stage": state["stage"]})
    if state["pending"]:
        if not pipeline_round:
            put_json(engine, run_file(rid, "next"), [pipeline_item(q) for q in state["pending"]])
            return json.dumps({"run_id": rid, "stage": state["stage"]})
        try:
            protocol_absorb(engine, req, state, src, adapter)
        except (LookupError, TypeError, ValueError, RecursionError, OSError, StopIteration):
            return protocol_partial(engine, req, state)
    if state["stage"] == settings()["metadata_stage"]:
        cursor = state["cursors"][-1] if state["cursors"] else None
        try:
            target = protocol_target(src, adapter, "inventory", cursor=cursor)
        except (LookupError, TypeError, ValueError, RecursionError):
            if cursor is None:
                raise
            return protocol_partial(engine, req, state, "protocol_continuation_incomplete")
        return protocol_queue(engine, req, state, "inventory", [(None, target)])
    if req["budget"]["size_only"]:
        if not state["plan_ready"]:
            candidates = (obj for obj in state["objects"].values() if protocol_count_requested(obj, req))
            for pos, obj in enumerate(candidates, state["answered"]):
                if state["bytes"] >= protocol_budget(req):
                    return protocol_partial(engine, req, state)
                try:
                    target = protocol_target(src, adapter, "row_count", identity=obj["id"])
                except (LookupError, TypeError, ValueError, RecursionError):
                    return protocol_partial(engine, req, state)
                try:
                    cut_batch([protocol_question(req, "row_count", pos, obj["id"], target)], req["budget"])
                except ValueError:
                    return protocol_partial(engine, req, state, "protocol_batch_incomplete")
                obj["approved_target"] = target
        state["plan_ready"] = True
        return protocol_result(engine, req, state, "planned", "planned")
    counts = [(o["id"], o["approved_target"]) for o in state["objects"].values() if protocol_count_requested(o, req) and "count" not in o]
    if counts:
        state["stage"] = "measure"
        return protocol_queue(engine, req, state, "row_count", counts)
    state["stage"] = settings()["source_done_stage"]
    return protocol_result(engine, req, state, state["stage"], "ok")
