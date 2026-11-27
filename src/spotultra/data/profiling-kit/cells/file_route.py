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
