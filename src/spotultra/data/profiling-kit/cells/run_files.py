import uuid


def run_id_for(req):
    rule = settings()["run_id"]
    rid = req.get("run_id")
    if rid is None:
        rid = uuid.uuid4().hex[: rule["random_hex_chars"]]
    rid = str(rid)
    if not re.fullmatch(rule["pattern"], rid):
        raise ValueError(message("run_id_invalid", run_id=rid, pattern=rule["pattern"]))
    return rid


def parse_request(request):
    req = json.loads(request) if isinstance(request, str) else json.loads(json.dumps(request))
    if not req.get("sources") and not req.get("source"):
        raise ValueError(message("no_sources"))
    req["run_id"] = run_id_for(req)
    req.setdefault("joins", [])
    return req


def run_folder(run_id):
    return fill(settings()["layout"]["runs"], {"run_id": run_id})


def run_file(run_id, key):
    layout = settings()["layout"]
    return run_folder(run_id) + layout["separator"] + layout["files"][key]


def put_json(engine, rel, obj):
    engine.put_file(rel, json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str))


def answers_folder(run_id):
    layout = settings()["layout"]
    return run_folder(run_id) + layout["separator"] + layout["answers"]


def read_json(engine, rel):
    text = engine.read_text(rel)
    return None if text is None else json.loads(text)
