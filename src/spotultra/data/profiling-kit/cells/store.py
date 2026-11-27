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


def source_folder(store):
    return profiles_path(fill(settings()["layout"]["profiles"]["source"], {"type": store["details"]["type"], "connection": store["connection"]}))


def in_folder(folder, name):
    return folder + settings()["layout"]["separator"] + name


def record_path(folder):
    return in_folder(folder, settings()["layout"]["profiles"]["record"])


def read_json(engine, rel):
    text = engine.read_text(rel)
    return None if text is None else json.loads(text)


def read_record(engine, folder):
    rel = record_path(folder)
    try:
        record = read_json(engine, rel)
    except ValueError:
        return None, [rel]
    if record is None or (isinstance(record, dict) and record.get("connection") and isinstance(record.get("contents"), dict)):
        return record, []
    return None, [rel]


def read_contents(engine, folder, contents):
    kinds = store_kinds()
    return {kind: engine.read_rows(in_folder(folder, kind), version, kinds[kind]["order"]) for kind, version in contents.items()}


def index_entries(engine):
    found, skipped = {}, []
    for kind in engine.folders(profiles_path()):
        for connection in engine.folders(profiles_path(kind)):
            folder = profiles_path(kind, connection)
            record, damaged = read_record(engine, folder)
            skipped += damaged
            if record:
                found[record["connection"]] = {"name": record["name"], "details": record["details"], "folder": folder}
    return found, skipped


def remove_other_types(engine, store):
    for kind in engine.folders(profiles_path()):
        if kind != store["details"]["type"] and store["connection"] in engine.folders(profiles_path(kind)):
            engine.remove(profiles_path(kind, store["connection"]))


def commit_profile(engine, store, rows, status):
    check_store(store)
    folder, kinds, statuses = source_folder(store), store_kinds(), settings()["statuses"]
    previous, _ = read_record(engine, folder)
    written = {kind: engine.write_rows(in_folder(folder, kind), kinds[kind]["columns"], rows.get(kind) or []) for kind in store["contents"]}
    run = {"refreshed_utc": now_utc(), "status": status, "contents": written}
    held = {"connection": store["connection"], "name": store["name"], "details": store["details"]}
    kept = previous is not None and status == statuses["partial"] and previous["status"] == statuses["ok"]
    record = dict(held, **{key: previous[key] for key in run}, attempt=run) if kept else dict(held, **run)
    put_json(engine, record_path(folder), record)
    remove_other_types(engine, store)
    return record, run


def stored_profile(engine, store):
    folder = source_folder(store)
    record, damaged = read_record(engine, folder)
    if record is None:
        return None, damaged
    return dict(read_contents(engine, folder, record["contents"]), stored=record), damaged


def store_profile(engine, store, rows, status, report):
    record, run = commit_profile(engine, store, rows, status)
    entries, skipped = index_entries(engine)
    head = report(dict(read_contents(engine, source_folder(store), run["contents"]), stored=record, skipped=skipped))
    put_json(engine, profiles_path(settings()["layout"]["profiles"]["index"]), {"connections": entries})
    return head
