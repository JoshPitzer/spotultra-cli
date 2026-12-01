from .... import config, datafiles
from ....core import library
from ....core.discovery import documented, joins
from ....core.kit import names as kit_names
from ....core.kit import request
from ....core.kit import result as kit_result
from ....exchange import layout


def profile(measured: dict, planned: bool = False) -> dict:
    return kit_result.profile(measured, library.spec_keys()["discovery"]["columns"]["name"], planned)


def candidates(measured: dict) -> list[tuple]:
    return joins.candidates(profile(measured)[layout.names()["profile_record"]["tables"]], probe_sampled=True)


def checks_for_request(profiled, mappings, inferred, *, planned=False):
    if not mappings:
        return request.join_checks(inferred)
    tables = profile(profiled, planned=planned)[layout.names()["profile_record"]["tables"]]
    checks = documented.resolve(tables, mappings, planning=True)
    requested = request.join_checks(documented.unique_pairs(checks), origin="documented")
    return requested + request.join_checks(documented.unspecified(inferred, mappings))


def with_evidence(profiled, summary, mappings, *, inventory_only=False):
    if not mappings:
        return summary
    checks = documented.resolve(summary["tables"], mappings, planning=True)
    texts = config.data(*datafiles.MESSAGES_CORE_DISCOVERY)["documented"]
    tables = {t["source"]: t["item"] for t in kit_result.tables(profiled)}
    measurements = {}
    for row in profiled.get("relationships") or []:
        if kit_result.single_column(row):
            ends = (tables.get(row["from_source"], row["from_source"]), row["from_columns"], tables.get(row["to_source"], row["to_source"]), row["to_columns"])
            measurements.setdefault(ends, []).append(row)
    for check in checks:
        if inventory_only:
            check.status, check.detail = "unverified", texts["unsupported"]
            continue
        if not check.pair:
            continue
        t, c, kt, kc, _ = check.pair
        rows = measurements.get((t["name"], c["name"], kt["name"], kc["name"]), [])
        if len(rows) == 1:
            _assess(check, rows[0], texts)
    return documented.publish(summary, checks)


def _assess(check, row, texts):
    outcome = row.get("outcome")
    if outcome == "enforced" and row.get("parent_key_verified") is True:
        check.status, check.detail = "verified", texts["enforced"]
        return
    if outcome != "checked":
        check.detail = texts["outcome"].format(outcome=outcome or "unverified", note=row.get("note") or texts["unchecked"])
        return
    if row.get("type_mismatch"):
        check.status, check.detail = "failed", texts["incompatible"]
        return
    if row.get("to_duplicate_keys"):
        check.status, check.detail = "failed", texts["duplicate"]
        return
    missing = kit_result.orphan_rows(row)
    if missing is not None and missing > 0:
        check.status, check.detail = "failed", texts["orphan_rows"].format(count=missing)
    elif row.get("parent_key_verified") is False:
        check.status, check.detail = "failed", texts["invalid_parent"]
    elif row.get("parent_key_verified") is not True:
        check.detail = texts["parent"]
    elif (missing == 0 and (row.get("from_rows_with_key") or 0) > 0) or row.get("sampled_child_contained") is True:
        check.status, check.detail = "verified", texts["verified"]


def related(profiled: dict, mappings=()) -> dict:
    summary = profile(profiled)
    pairs = joins.candidates(summary[layout.names()["profile_record"]["tables"]], known_keys=kit_result.verified_parents(profiled))
    found = joins.measured(summary, kit_result.joins(profiled), documented.unspecified(pairs, mappings), kit_names.messages()["profile"])
    found[layout.names()["profile_record"]["notes"]].extend(kit_result.unchecked(profiled))
    return with_evidence(profiled, found, mappings)


def planned_pairs(planned: dict, cap: int, mappings=()) -> tuple[list[tuple], int]:
    return joins.planned_pairs(
        profile(planned, planned=True),
        kit_result.declared_joins(planned),
        kit_result.declared_keys(planned),
        cap,
        {tuple(v.casefold() for v in m.child) for m in mappings},
    )


def source_related(profiled: dict, left: int, cap: int, mappings=()) -> dict:
    specified = {tuple(v.casefold() for v in m.child) for m in mappings}
    checked = kit_result.joins(profiled)
    if specified:
        checked = [item for item in checked if tuple(v.casefold() for v in documented.child_of_link(item[0])) not in specified]
    summary = joins.source_related(
        profile(profiled),
        kit_result.declared_joins(profiled),
        checked,
        kit_result.enforced(profiled),
        kit_result.unchecked(profiled),
        left,
        cap,
        kit_names.messages()["profile"],
        kit_result.verified_parents(profiled),
    )
    return with_evidence(profiled, summary, mappings)
