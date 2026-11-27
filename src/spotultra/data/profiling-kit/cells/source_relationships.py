def new_relationship(number, name, origin, frm, from_cols, to, to_cols, enabled, trusted):
    return {
        "number": number,
        "name": name,
        "origin": origin,
        "from_object": frm,
        "from_columns": list(from_cols),
        "to_object": to,
        "to_columns": list(to_cols),
        "enabled": enabled,
        "trusted": trusted,
        "status": None,
        "parent_unique": None,
        "index_support": None,
        "est_bytes": None,
        "note": None,
        "type_mismatch": None,
        "check": False,
    }


def signature(frm, from_cols, to, to_cols):
    return (frm, tuple(str(c).lower() for c in from_cols), to, tuple(str(c).lower() for c in to_cols))


def resolve_object(model, name):
    objs = model["objects"]
    if name in objs:
        return objs[name]
    low = [o for k, o in objs.items() if k.lower() == str(name).lower()]
    if len(low) == 1:
        return low[0]
    bare = [o for o in objs.values() if str(o["name"]).lower() == str(name).lower()]
    return bare[0] if len(bare) == 1 else None


def column_of(o, name):
    exact = [c for c in o["columns"] if c["name"] == name]
    if exact:
        return exact[0]
    low = [c for c in o["columns"] if str(c["name"]).lower() == str(name).lower()]
    return low[0] if len(low) == 1 else None


def declared_relationships(model, rels):
    declared = {}
    for fk in model["foreign_keys"]:
        r = new_relationship(
            len(rels) + 1, fk["name"], origins()["declared"], fk["from"], fk["from_columns"], fk["to"], fk["to_columns"], fk["enabled"], fk["trusted"]
        )
        declared[signature(fk["from"], fk["from_columns"], fk["to"], fk["to_columns"])] = r
        if fk["enabled"] and fk["trusted"]:
            r.update(status=outcomes()["enforced"], note=message("enforced"))
        else:
            if fk["enabled"] is not None or fk["trusted"] is not None:
                state = message("state_disabled") if fk["enabled"] is False else message("state_not_trusted")
                r["note"] = message("not_enforced", state=state)
            r["check"] = True
        rels.append(r)
    return declared


def requested_relationships(model, req, rels, declared):
    for j in req["joins"]:
        to_cols = j.get("to_columns") or j["from_columns"]
        child, parent = resolve_object(model, j["from"]), resolve_object(model, j["to"])
        r = new_relationship(
            len(rels) + 1,
            j.get("name"),
            j.get("origin") or origins()["requested"],
            child["key"] if child else j["from"],
            j["from_columns"],
            parent["key"] if parent else j["to"],
            to_cols,
            None,
            None,
        )
        missing = [n for n, o in ((j["from"], child), (j["to"], parent)) if o is None]
        bad = [] if missing else [(c, o) for cols, o in ((j["from_columns"], child), (to_cols, parent)) for c in cols if column_of(o, c) is None]
        if missing or bad:
            reason = message("relationship_unknown", name=missing[0]) if missing else message("relationship_column", column=bad[0][0], object=bad[0][1]["key"])
            r.update(status=outcomes()["skipped"], note=join_notes(reason, j.get("note")))
            rels.append(r)
            continue
        r["from_columns"] = [column_of(child, c)["name"] for c in j["from_columns"]]
        r["to_columns"] = [column_of(parent, c)["name"] for c in to_cols]
        same = declared.get(signature(r["from_object"], r["from_columns"], r["to_object"], r["to_columns"]))
        if same is not None:
            same["note"] = join_notes(same["note"], message("requested_declared"), j.get("note"))
            continue
        r.update(check=True, note=join_notes(message("requested"), j.get("note")))
        rels.append(r)


def parent_unique(o, cols):
    a = kit_data("answers")
    want = sorted(str(c).lower() for c in cols)
    for k in o["keys"]:
        if sorted(str(c).lower() for c in k["columns"]) == want:
            return k["type"]
    for ix in o["indexes"]:
        if ix["unique"] and sorted(str(c).lower() for c in ix["columns"]) == want:
            return a["unique_index_type"]
    return None


def index_support(model, o, cols):
    if "indexes" not in model["kinds"]:
        return None
    want = sorted(str(c).lower() for c in cols)
    return any(sorted(str(c).lower() for c in ix["columns"][: len(want)]) == want for ix in o["indexes"])


def type_note(child, parent, r):
    for a, b in zip(r["from_columns"], r["to_columns"], strict=False):
        ca, cb = column_of(child, a), column_of(parent, b)
        if ca and cb and ca["type_class"] != cb["type_class"]:
            r["type_mismatch"] = True
            return message("type_mismatch", from_type=ca["data_type"], to_type=cb["data_type"])
    r["type_mismatch"] = False
    return None


def plan_check(r, model, asker, src, budget, spent):
    child, parent = model["objects"].get(r["from_object"]), model["objects"].get(r["to_object"])
    if child is None or parent is None:
        name = r["from_object"] if child is None else r["to_object"]
        r.update(status=outcomes()["skipped"], note=join_notes(r["note"], message("relationship_unknown", name=name)))
        return spent, []
    r["parent_unique"] = parent_unique(parent, r["to_columns"])
    r["index_support"] = index_support(model, parent, r["to_columns"])
    r["note"] = join_notes(r["note"], type_note(child, parent, r))
    if not asker.can_check() or not r["from_columns"]:
        r.update(status=outcomes()["not_checked"], note=join_notes(r["note"], src.get("not_checked_reason")))
        return spent, []
    dup = r["parent_unique"] is None and asker.can_dedupe()
    cb = None if child["is_view"] else child["bytes"]
    pb = None if parent["is_view"] else parent["bytes"]
    if cb is None or ((dup or not r["index_support"]) and pb is None):
        r.update(
            status=outcomes()["skipped"], note=join_notes(r["note"], message("relationship_unsized", object=child["key"] if cb is None else parent["key"]))
        )
        return spent, []
    est = cb + (0 if r["index_support"] else (pb or 0)) + ((pb or 0) if dup else 0)
    r["est_bytes"] = est
    if est > budget["max_scan_bytes_per_source"]:
        r.update(status=outcomes()["skipped"], note=message("over_source", note=r["note"], cap=fmt_bytes(budget["max_scan_bytes_per_source"])))
        return spent, []
    if spent + est > budget["max_scan_bytes_total"]:
        r.update(status=outcomes()["skipped"], note=message("over_run", note=r["note"], cap=fmt_bytes(budget["max_scan_bytes_total"])))
        return spent, []
    r["status"] = outcomes()["planned"]
    asks = [("orphans", asker.orphans(child, r["from_columns"], parent, r["to_columns"]))]
    if dup:
        r["note"] = join_notes(r["note"], message("parent_not_unique"))
        asks.append(("duplicates", asker.duplicates(parent, r["to_columns"])))
    return spent + est, asks


def plan_relationships(model, req, asker, src, objs, spent):
    rels = []
    declared = declared_relationships(model, rels)
    requested_relationships(model, req, rels, declared)
    rank = {o["key"]: i for i, o in enumerate(objs, 1)}
    questions = []
    for r in sorted([r for r in rels if r["check"]], key=lambda r: (rank.get(r["from_object"], len(rank) + 1), r["number"])):
        spent, asks = plan_check(r, model, asker, src, req["budget"], spent)
        for i, (kind, q) in enumerate(asks):
            questions.append(
                new_question(
                    q,
                    question_name(kind, relationship=r["number"]),
                    kind,
                    object=r["from_object"] if kind == "orphans" else r["to_object"],
                    relationship=r["number"],
                    strategy="whole",
                    est_bytes=r["est_bytes"],
                    index_support=r["index_support"],
                    order=[2, rank.get(r["from_object"], 0), r["number"], i],
                )
            )
    return rels, questions, spent
