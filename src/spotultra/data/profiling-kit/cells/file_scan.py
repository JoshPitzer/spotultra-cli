def pick_files(files, fraction):
    k = max(1, min(len(files), ceil_count(len(files), fraction)))
    step = len(files) / k
    return [files[int(i * step)] for i in range(k)]


def parse_memory(text):
    rule = file_rules()["memory_units"]
    if text is None:
        return None
    m = re.match(rule["pattern"], str(text))
    if not m:
        return None
    unit = (m.group(2) or rule["default_unit"]).lower()
    if unit not in rule["units"]:
        return None
    return int(float(m.group(1)) * rule["units"][unit])


def memory_cap(budget, memory):
    cap = budget["max_scan_bytes_per_source"]
    if not memory:
        return cap, message("memory_unknown", cap=fmt_bytes(cap))
    cap = min(cap, int(memory * budget["memory_share"]))
    return cap, message("memory", memory=fmt_bytes(memory), share=budget["memory_share"], cap=fmt_bytes(cap))


def plan_source(s, size, budget, spent, memory):
    b, files = size.get("bytes"), size.get("files")
    strategies = settings()["strategies"]
    rows_cap = int(min(s.get("max_rows") or budget["max_rows_profiled"], budget["max_rows_profiled"]))
    bytes_cap, memory_note = memory_cap(budget, memory)
    plan = {
        "strategy": None,
        "est_scan_bytes": None,
        "file_fraction": None,
        "max_rows": rows_cap,
        "size_bytes": b,
        "row_fraction": s.get("sample_fraction"),
        "note": None,
    }
    if b is None:
        if not budget["allow_unsized"]:
            plan.update(strategy=strategies["skip"], note=join_notes(message("unsized_skip"), memory_note))
            return plan
        plan.update(strategy=strategies["capped"], note=join_notes(message("unsized_capped", rows=rows_cap), memory_note))
        return plan
    if b <= budget["full_scan_max_bytes"]:
        plan.update(strategy=strategies["full"], est_scan_bytes=b, note=message("full", size=fmt_bytes(b)))
    elif files and files > 1:
        frac = max(min(budget["sample_target_bytes"], bytes_cap) / b, 1 / files)
        k = max(1, ceil_count(files, frac))
        est = int(b * k / files)
        plan.update(
            strategy=strategies["file_sample"],
            est_scan_bytes=est,
            file_fraction=k / files,
            note=message("file_sample", size=fmt_bytes(b), files=files, k=k, est=fmt_bytes(est)),
        )
    else:
        plan.update(strategy=strategies["row_sample"], est_scan_bytes=b, note=message("row_sample", size=fmt_bytes(b), rows=rows_cap))
    if plan["est_scan_bytes"] > bytes_cap:
        plan.update(strategy=strategies["skip"], note=message("over_source", note=plan["note"], cap=fmt_bytes(bytes_cap)))
    elif spent + plan["est_scan_bytes"] > budget["max_scan_bytes_total"]:
        plan.update(strategy=strategies["skip"], note=message("over_run", note=plan["note"], cap=fmt_bytes(budget["max_scan_bytes_total"])))
    plan["note"] = join_notes(plan["note"], memory_note)
    return plan
