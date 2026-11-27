def column_alias(index, measure):
    return fill(file_rules()["alias"], {"index": index, "measure": measure})


def cast_alias(index, label):
    return fill(file_rules()["cast_alias"], {"index": index, "label": label})


def column_items(engine, index, name, tc, exact, opts):
    rules, dialect = file_rules(), file_dialect(engine)
    c = file_quote(engine, name)

    def item(expr, alias):
        return fill(rules["aggregate_item"], {"expr": expr, "alias": alias})

    out = [item(fill(rules["measures"]["nonnull"], {"column": c}), column_alias(index, "nonnull"))]
    for m in rules["measures_by_class"].get(tc, []):
        if m == "cast":
            out += [item(fill(rules["measures"]["cast"], {"column": c, "target": target}), cast_alias(index, label)) for label, target in rules["cast_probes"]]
        elif m == "distinct" and not exact:
            out.append(item(fill(dialect["approx_distinct"], {"column": c, "rsd": opts["approx_rsd"]}), column_alias(index, m)))
        else:
            out.append(item(fill(rules["measures"][m], {"column": c}), column_alias(index, m)))
    return out


def file_column_row(index, name, dtype, tc, rows, exact, agg):

    def get(m):
        return agg.get(column_alias(index, m))

    nn = as_int(get("nonnull")) or 0
    row = {
        "ordinal": index + 1,
        "column_name": name,
        "data_type": dtype,
        "type_class": tc,
        "nulls": rows - nn,
        "distinct_count": as_int(get("distinct")),
        "distinct_exact": exact if column_alias(index, "distinct") in agg else None,
        "min_value": as_text(get("min")),
        "max_value": as_text(get("max")),
        "mean": as_float(get("mean")),
        "stddev": as_float(get("stdev")),
        "min_length": as_int(get("min_len")),
        "max_length": as_int(get("max_len")),
        "blank_count": as_int(get("blank")),
        "castable_json": None,
    }
    if "cast" in file_rules()["measures_by_class"].get(tc, []) and nn:
        probes = {label: as_int(agg.get(cast_alias(index, label))) for label, _ in file_rules()["cast_probes"]}
        row["castable_json"] = json.dumps({lb: percent(n, nn, "share") for lb, n in probes.items()})
    return row


def add_top_values(engine, view, out, opts):
    rules = file_rules()
    low = [r for r in out if r["distinct_count"] is not None and 0 < r["distinct_count"] <= opts["listed_values"]]
    if not low:
        return []
    branches = [fill(rules["top_values_branch"], {"ordinal": r["ordinal"], "column": file_quote(engine, r["column_name"]), "view": view}) for r in low]
    res = engine.query(fill(rules["top_values_query"], {"branches": rules["union"].join(branches)}))
    by = {}
    for x in res:
        by.setdefault(int(x["o"]), []).append([as_text(x["v"], "top_value"), int(x["n"])])
    listed = []
    for r in low:
        values = by.get(r["ordinal"], [])
        r["distinct_count"], r["distinct_exact"] = len(values), True
        if len(values) <= opts["listed_values"]:
            listed += [{"column_name": r["column_name"], "value": v, "count": n} for v, n in values]
    return listed


def profile_columns(engine, view, rows, opts):
    rules = file_rules()
    cols = engine.columns(view)
    exact = rows <= opts["exact_distinct_max_rows"] and len(cols) <= opts["exact_distinct_max_columns"]
    items, plan = [], []
    for i, (name, dtype) in enumerate(cols):
        tc = file_type_class(dtype)
        items += column_items(engine, i, name, tc, exact, opts)
        plan.append((i, name, dtype, tc))
    agg = engine.query(fill(rules["aggregate_query"], {"items": rules["item_separator"].join(items), "view": view}))[0] if items else {}
    out = [file_column_row(i, name, dtype, tc, rows, exact, agg) for i, name, dtype, tc in plan]
    return out, add_top_values(engine, view, out, opts)
