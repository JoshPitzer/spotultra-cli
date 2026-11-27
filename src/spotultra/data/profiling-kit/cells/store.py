def store_kinds():
    return kit_data("store")["kinds"]


def profiles_path(*parts):
    layout = settings()["layout"]
    return layout["separator"].join([layout["profiles"]["folder"], *parts])


def source_folder(store):
    return profiles_path(fill(settings()["layout"]["profiles"]["source"], {"type": store["details"]["type"], "connection": store["connection"]}))


def in_folder(folder, name):
    return folder + settings()["layout"]["separator"] + name


def record_path(folder):
    return in_folder(folder, settings()["layout"]["profiles"]["record"])


def read_json(engine, rel):
    text = engine.read_text(rel)
    return None if text is None else json.loads(text)


def index_entries(engine):
    found = {}
    for kind in engine.folders(profiles_path()):
        for connection in engine.folders(profiles_path(kind)):
            folder = profiles_path(kind, connection)
            record = read_json(engine, record_path(folder))
            if record:
                found[record["connection"]] = {"name": record["name"], "details": record["details"], "folder": folder}
    return found


def store_profile(engine, store, rows, status):
    folder, kinds = source_folder(store), store_kinds()
    contents = {kind: engine.write_rows(in_folder(folder, kind), kinds[kind]["columns"], rows.get(kind) or []) for kind in store["contents"]}
    record = {
        "connection": store["connection"],
        "name": store["name"],
        "details": store["details"],
        "refreshed_utc": now_utc(),
        "status": status,
        "contents": contents,
    }
    put_json(engine, record_path(folder), record)
    put_json(engine, profiles_path(settings()["layout"]["profiles"]["index"]), {"connections": index_entries(engine)})
    return record


def stored_profile(engine, store):
    folder = source_folder(store)
    record = read_json(engine, record_path(folder))
    if record is None:
        return None
    kinds = store_kinds()
    rows = {kind: engine.read_rows(in_folder(folder, kind), version, kinds[kind]["order"]) for kind, version in record["contents"].items()}
    return dict(rows, stored=record)
