def store_kinds():
    return kit_data("store")["kinds"]


def profiles_path(*parts):
    layout = settings()["layout"]
    return layout["separator"].join([layout["profiles"]["folder"], *parts])


def check_store(store):
    names, kinds = settings()["layout"]["profiles"]["names"], store_kinds()
    kind, connection = str(store["details"]["type"]), str(store["connection"])
    if not re.fullmatch(names["type"], kind) or not re.fullmatch(names["connection"], connection):
        raise ValueError(message("store_names", type=kind, connection=connection))
    unknown = [k for k in store["contents"] if k not in kinds]
    if unknown or not store["contents"]:
        raise ValueError(message("store_kinds", kinds=settings()["list_separator"].join(unknown), known=settings()["list_separator"].join(kinds)))


def folder_of(kind, connection):
    return profiles_path(fill(settings()["layout"]["profiles"]["source"], {"type": kind, "connection": connection}))


def source_folder(store):
    return folder_of(store["details"]["type"], store["connection"])


def in_folder(folder, name):
    return folder + settings()["layout"]["separator"] + name


def record_path(folder):
    return in_folder(folder, settings()["layout"]["profiles"]["record"])


def stored_run(run):
    statuses, kinds = settings()["statuses"], store_kinds()
    if not isinstance(run, dict) or not isinstance(run.get("refreshed_utc"), str) or run.get("status") not in (statuses["ok"], statuses["partial"]):
        return False
    held = run.get("contents")
    return isinstance(held, dict) and bool(held) and set(held) <= set(kinds) and all(type(v) is int and v >= 0 for v in held.values())


def well_formed(record, kind, connection):
    if not isinstance(record, dict) or not stored_run(record) or not isinstance(record.get("name"), str):
        return False
    details = record.get("details")
    if record.get("connection") != connection or not isinstance(details, dict) or details.get("type") != kind:
        return False
    return "attempt" not in record or stored_run(record["attempt"])


def record_text(engine, rel):
    try:
        return engine.read_text(rel), True
    except Exception:
        return None, False


def read_record(engine, kind, connection):
    rel = record_path(folder_of(kind, connection))
    text, readable = record_text(engine, rel)
    if readable and text is None:
        return None, []
    try:
        record = json.loads(text) if readable else None
        return (record, []) if well_formed(record, kind, connection) else (None, [rel])
    except Exception:
        return None, [rel]


def read_contents(engine, folder, contents):
    kinds = store_kinds()
    return {kind: engine.read_rows(in_folder(folder, kind), version, kinds[kind]["order"]) for kind, version in contents.items()}


def listed(engine, rel):
    try:
        return [str(name) for name in engine.folders(rel)], []
    except Exception:
        return [], [rel]


def index_entries(engine):
    found, skipped = {}, []
    try:
        kinds, unlisted = listed(engine, profiles_path())
        for kind in kinds:
            connections, missed = listed(engine, profiles_path(kind))
            unlisted += missed
            for connection in connections:
                record, damaged = read_record(engine, kind, connection)
                skipped += damaged
                if record:
                    found[connection] = {"name": record["name"], "details": record["details"], "folder": folder_of(kind, connection)}
        return (None if unlisted else found), skipped + unlisted
    except Exception:
        return None, [*skipped, profiles_path()]


def remove_other_types(engine, store):
    kinds, missed = listed(engine, profiles_path())
    for kind in (k for k in kinds if k != store["details"]["type"]):
        connections, unlisted = listed(engine, profiles_path(kind))
        missed += unlisted
        if store["connection"] in connections:
            try:
                engine.remove(folder_of(kind, store["connection"]))
            except Exception:
                missed.append(folder_of(kind, store["connection"]))
    return missed


def commit_profile(engine, store, rows, status, provenance=None):
    check_store(store)
    folder, kinds, statuses = source_folder(store), store_kinds(), settings()["statuses"]
    previous, damaged = read_record(engine, store["details"]["type"], store["connection"])
    if damaged and status == statuses["partial"]:
        return None, None, damaged
    written = {kind: engine.write_rows(in_folder(folder, kind), kinds[kind]["columns"], rows.get(kind) or []) for kind in store["contents"]}
    run = {
        "connection": store["connection"],
        "name": store["name"],
        "details": store["details"],
        "refreshed_utc": now_utc(),
        "status": status,
        "contents": written,
    }
    if provenance:
        run.update(provenance)
    kept = previous is not None and status == statuses["partial"] and previous["status"] == statuses["ok"]
    record = dict(previous, attempt=run) if kept else run
    put_json(engine, record_path(folder), record)
    return record, run, remove_other_types(engine, store)


def stored_profile(engine, store):
    folder = source_folder(store)
    record, damaged = read_record(engine, store["details"]["type"], store["connection"])
    if record is None or record.get("protocol_signature") != store.get("protocol_signature"):
        return None, damaged
    if "protocol_signature" in store and (record["status"] != settings()["statuses"]["ok"] or record["details"] != store["details"]):
        return None, damaged
    try:
        rows = read_contents(engine, folder, record["contents"])
    except Exception:
        return None, [record_path(folder)]
    return dict(rows, stored=record), damaged


def store_profile(engine, store, rows, status, report, provenance=None):
    record, run, missed = commit_profile(engine, store, rows, status, provenance)
    if record is None:
        return report(dict({kind: rows.get(kind) or [] for kind in store["contents"]}, skipped=missed))
    entries, skipped = index_entries(engine)
    held = dict(read_contents(engine, source_folder(store), run["contents"]), stored=record, skipped=list(dict.fromkeys(missed + skipped)))
    head = report(held)
    if entries is None:
        return head
    try:
        put_json(engine, profiles_path(settings()["layout"]["profiles"]["index"]), {"connections": entries})
    except Exception as e:
        head = report(dict(held, index_error=error_text(e)))
    return head
