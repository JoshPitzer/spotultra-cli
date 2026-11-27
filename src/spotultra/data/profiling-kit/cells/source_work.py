def origins():
    return settings()["relationships"]["origins"]


def outcomes():
    return settings()["relationships"]["outcomes"]


def question_name(template_key, **values):
    return fill(settings()["question_names"][template_key], values)


def answer_file(q):
    return q["name"] + settings()["answer_extensions"][q["answer"]]


def new_question(q, name, kind, **fields):
    out = {
        "name": name,
        "kind": kind,
        "object": None,
        "column": None,
        "relationship": None,
        "strategy": None,
        "est_rows": None,
        "est_bytes": None,
        "index_support": None,
        "order": [0, 0, 0, 0],
        "metadata": False,
        "skip": None,
        "path": None,
        "query": None,
    }
    out.update(q)
    out.update(fields, name=name, kind=kind)
    return out


def metadata_questions(asker):
    return [new_question(q, question_name("metadata", kind=q["kind"]), q["kind"], metadata=True) for q in asker.metadata()]


def pipeline_item(q):
    item = {"name": q["name"], "query": q["query"], "file": answer_file(q)}
    if q.get("path"):
        item["path"] = q["path"]
    return item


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
        "done": state["stage"] == settings()["source_done_stage"],
    }


def consistent_frequencies(values, population, nonnull, nulls):
    total = null_total = 0
    for value, count in values:
        if count is None or count <= 0:
            return False
        total += count
        if value is None:
            null_total += count
    return (population is None or 0 <= total <= population) and (nonnull is None or total - null_total <= nonnull) and (nulls is None or null_total <= nulls)


def row_limit(budget, table, strategy):
    size = budget["sample_rows"]
    if strategy in ("sample", "capped") and (type(size) is not int or size <= 0):
        raise ValueError(message("invalid_sample_rows"))
    if strategy == "sample":
        if type(budget["sample_seed"]) is not int:
            raise ValueError(message("invalid_sample_seed"))
        known = table.get("row_count")
        if known is not None and known > 0:
            return min(size, known)
    return size
