def key_type(c):
    rule = file_rules()["key_types"]
    t = c["data_type"].lower()
    if c["type_class"] == rule["text_class"]:
        return True
    if c["type_class"] != rule["number_class"] or t.startswith(tuple(rule["fraction_prefixes"])):
        return False
    m = re.match(rule["decimal_scale_pattern"], t)
    return not m or m.group(1) == rule["whole_scale"]


def find_keys(engine, view, rows, columns, declared, opts):
    rules = file_rules()
    rule = rules["key_types"]
    keys = []
    if rows == 0:
        return keys
    eligible = [c for c in columns if key_type(c) and c["nulls"] == 0]
    singles = [
        c for c in eligible if c["distinct_count"] is not None and c["distinct_count"] >= rows * (1 if c["distinct_exact"] else rule["approx_key_share"])
    ]
    named = [c for c in singles if key_like(c["column_name"])]
    singles = named + [c for c in singles if c not in named][: rule["unnamed_single_keys"]]
    checks = [[c["column_name"]] for c in singles]
    if not singles:
        ranked = sorted(eligible, key=lambda c: (not key_like(c["column_name"]), -(c["distinct_count"] or 0)))[: opts["key_pair_columns"]]
        checks = [[a["column_name"], b["column_name"]] for i, a in enumerate(ranked) for b in ranked[i + 1 :]]
    for d in declared:
        if d not in checks:
            checks.append(list(d))
    if not checks:
        return keys
    aliases = [fill(rules["key_count_alias"], {"index": i}) for i in range(len(checks))]
    sub = [
        fill(
            rules["key_count_item"], {"columns": rules["item_separator"].join(file_quote(engine, c) for c in ks), "view": view, "index": i, "alias": aliases[i]}
        )
        for i, ks in enumerate(checks)
    ]
    res = engine.query(fill(rules["key_count_query"], {"items": rules["item_separator"].join(sub)}))[0]
    return [{"columns": settings()["list_separator"].join(ks)} for i, ks in enumerate(checks) if int(res[aliases[i]]) == rows]
