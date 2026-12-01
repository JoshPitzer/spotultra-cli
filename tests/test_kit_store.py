import json
import sqlite3

import pytest
from kit_test_support import KINDS, PARENT, Lake, SourceLake, _body, _measured, _request, _result, _source_cells, drive_pipeline

from spotultra import config
from spotultra.core.kit import names as kit_names
from spotultra.core.kit import result as kit_result

CRM = "11111111-1111-1111-1111-111111111111"
ERP = "22222222-2222-2222-2222-222222222222"


def _source(lake, connection=CRM, kind="AzureDataLakeStorage"):
    return json.loads(lake.files[f"Files/profiles/{kind}/{connection}/source.json"])


def _rows(lake, step):
    return {t["item"]: t["rows_total"] for t in _result(lake, step)["tables"]}


def test_relate_and_store_writes_each_kind_then_source_json_then_the_index():
    cells, lake = _source_cells(), Lake()
    _measured(lake)
    cells["run_request"](lake, _request("joins", joins=[]), 0)
    record = _source(lake)
    assert record["contents"] == {kind: 0 for kind in KINDS} and record["status"] == "ok" and record["refreshed_utc"]
    assert record["connection"] == CRM and record["name"] == "CRM silver" and record["details"]["type"] == "AzureDataLakeStorage"
    index = json.loads(lake.files["Files/profiles/index.json"])
    assert index == {"connections": {CRM: {"name": "CRM silver", "details": record["details"], "folder": f"Files/profiles/AzureDataLakeStorage/{CRM}"}}}
    result = _result(lake, "joins")
    assert result["stored"] == record and [t["item"] for t in result["tables"]] == ["Account", "Contact"]
    assert [c["column_name"] for c in result["columns"]] == ["AccountID", "Status"] and [v["value"] for v in result["values"]] == ["A", "I"]
    assert set(result["columns"][0]) == {c for c, _ in cells["store_kinds"]()["columns"]["columns"]} and "top_values_json" not in result["columns"][0]


def test_long_text_extrema_survive_profile_storage_and_reload():
    cells, lake = _source_cells(), Lake()
    prefix = "界" * 300
    low, high = prefix + " A", prefix + " Z"
    column = cells["file_column_row"](0, "Description", "string", "string", 2, True, {"c0_min": low, "c0_max": high})
    req = _request("joins", joins=[])
    _measured(lake)
    measured = _result(lake, "measure")
    measured["columns"] = [dict(column, source="account")]
    lake.files[req["measured"]] = json.dumps(measured)
    cells["run_profile"](lake, req)
    cells["run_profile"](lake, _request("plan"))
    [stored] = _result(lake, "plan")["columns"]
    assert (stored["min_value"], stored["max_value"]) == (low, high)


def test_file_value_counts_preserve_long_identifiers_after_reload():
    cells, lake = _source_cells(), Lake()
    prefix = "界" * 80
    first, second = prefix + "A", prefix + "Z"
    column = {"ordinal": 1, "column_name": "Identifier", "data_type": "string", "type_class": "string", "distinct_count": 2, "nulls": 0}
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE accounts (Identifier TEXT)")
        db.executemany("INSERT INTO accounts VALUES (?)", [(first,), (second,), (first,)])

        class Engine:
            dialect = "spark"

            def query(self, sql):
                return [dict(row) for row in db.execute(sql.replace(" AS STRING)", " AS TEXT)"))]

        values = cells["add_top_values"](Engine(), "accounts", [column], {"listed_values": 2})

    store = _request("joins", joins=[])
    _measured(lake)
    measured = _result(lake, "measure")
    measured.update(columns=[dict(column, source="account")], values=[dict(v, source="account") for v in values], keys=[])
    lake.files[store["measured"]] = json.dumps(measured)
    cells["run_profile"](lake, store)
    cells["run_profile"](lake, _request("plan"))
    summary = kit_result.profile(_result(lake, "plan"), "Name")
    account = next(t for t in summary["tables"] if t["name"] == "Account")
    [identifier] = account["columns"]
    assert identifier["values"] == [{"value": first, "count": 2}, {"value": second, "count": 1}]


def test_a_stored_profile_is_returned_by_the_plan_pass_without_touching_the_source_unless_refreshed():
    cells, lake = _source_cells(), Lake()
    _measured(lake)
    cells["run_profile"](lake, _request("joins", joins=[]))
    head = json.loads(cells["run_profile"](lake, _request("plan")))
    assert head["status"] == "ok" and _result(lake, "plan") == {**_result(lake, "joins"), **head}
    with pytest.raises(AssertionError, match="the source was touched"):
        cells["run_profile"](lake, _request("plan", refresh=True))
    with pytest.raises(AssertionError, match="the source was touched"):
        cells["run_profile"](lake, _request("plan", connection=ERP))


def test_a_run_failing_part_way_leaves_the_last_complete_profile_whole():
    cells, lake = _source_cells(), Lake()
    _measured(lake)
    cells["run_profile"](lake, _request("joins", joins=[]))
    before = _source(lake)
    _measured(lake, rows=30)
    lake.failing = "keys"
    with pytest.raises(RuntimeError):
        cells["run_profile"](lake, _request("joins", joins=[]))
    assert _source(lake) == before and len(lake.delta[f"Files/profiles/AzureDataLakeStorage/{CRM}/tables"]) == 2
    cells["run_profile"](lake, _request("plan"))
    assert {t["item"]: t["rows_total"] for t in _result(lake, "plan")["tables"]}["Account"] == 3
    lake.failing = None
    cells["run_profile"](lake, _request("joins", joins=[]))
    assert _source(lake)["contents"] == {"tables": 2, "columns": 2, "keys": 1, "relationships": 1, "values": 1}
    cells["run_profile"](lake, _request("plan"))
    assert {t["item"]: t["rows_total"] for t in _result(lake, "plan")["tables"]}["Account"] == 30


def test_a_second_connection_gets_its_own_folder_and_both_are_in_the_index():
    cells, lake = _source_cells(), Lake()
    _measured(lake)
    _measured(lake, ERP, "partial")
    cells["run_profile"](lake, _request("joins", joins=[]))
    cells["run_profile"](lake, _request("joins", connection=ERP, joins=[], name="ERP silver"))
    assert set(json.loads(lake.files["Files/profiles/index.json"])["connections"]) == {CRM, ERP}
    assert _source(lake, ERP)["status"] == "partial" and _source(lake)["status"] == "ok"
    assert json.loads(cells["run_profile"](lake, _request("plan", connection=ERP)))["status"] == "partial"


def test_a_measure_that_failed_whole_is_not_stored():
    cells, lake = _source_cells(), Lake()
    _measured(lake, status="failed")
    head = json.loads(cells["run_profile"](lake, _request("joins", joins=[])))
    assert head["status"] == "failed" and "stored" not in _result(lake, "joins") and not lake.delta
    assert not any(path.startswith("Files/profiles") for path in lake.files)


def test_a_partial_refresh_keeps_the_complete_profile_and_records_the_attempt_beside_it():
    cells, lake = _source_cells(), Lake()
    _measured(lake)
    cells["run_profile"](lake, _request("joins", joins=[]))
    complete = _source(lake)
    _measured(lake, status="partial", rows=30)
    head = json.loads(cells["run_profile"](lake, _request("joins", joins=[])))
    record = _source(lake)
    assert head["status"] == "partial" and _rows(lake, "joins")["Account"] == 30 and _result(lake, "joins")["stored"] == record
    assert {k: record[k] for k in ("refreshed_utc", "status", "contents")} == {k: complete[k] for k in ("refreshed_utc", "status", "contents")}
    assert record["attempt"]["status"] == "partial" and record["attempt"]["contents"] == {kind: 1 for kind in KINDS}
    assert json.loads(cells["run_profile"](lake, _request("plan")))["status"] == "ok" and _rows(lake, "plan")["Account"] == 3
    _measured(lake, rows=40)
    cells["run_profile"](lake, _request("joins", joins=[]))
    assert "attempt" not in _source(lake) and _source(lake)["contents"] == {kind: 2 for kind in KINDS}
    cells["run_profile"](lake, _request("plan"))
    assert _rows(lake, "plan")["Account"] == 40


def test_a_partial_refresh_that_cannot_read_the_record_leaves_it_and_names_it_while_a_complete_one_rewrites_it():
    cells, lake = _source_cells(), Lake()
    _measured(lake)
    cells["run_profile"](lake, _request("joins", joins=[]))
    path, complete, versions = f"Files/profiles/AzureDataLakeStorage/{CRM}/source.json", _source(lake), {k: len(v) for k, v in lake.delta.items()}
    lake.raising = {path: OSError("the read failed")}
    _measured(lake, status="partial", rows=30)
    head = json.loads(cells["run_profile"](lake, _request("joins", joins=[])))
    lake.raising = {}
    assert head["status"] == "partial" and _source(lake) == complete and {k: len(v) for k, v in lake.delta.items()} == versions
    assert _result(lake, "joins")["skipped"] == [path] and "stored" not in _result(lake, "joins") and _rows(lake, "joins")["Account"] == 30
    lake.raising = {path: OSError("the read failed")}
    _measured(lake, rows=40)
    cells["run_profile"](lake, _request("joins", joins=[]))
    lake.raising = {}
    assert _source(lake)["status"] == "ok" and _source(lake)["contents"] == {kind: 1 for kind in KINDS}


def test_a_damaged_record_of_another_connection_never_blocks_a_store_and_is_named():
    cells, lake = _source_cells(), Lake()
    _measured(lake, ERP)
    cells["run_profile"](lake, _request("joins", connection=ERP, joins=[], name="ERP silver"))
    damaged = f"Files/profiles/AzureDataLakeStorage/{ERP}/source.json"
    lake.files[damaged] = lake.files[damaged][:20]
    _measured(lake)
    assert json.loads(cells["run_profile"](lake, _request("joins", joins=[])))["status"] == "ok"
    assert _result(lake, "joins")["skipped"] == [damaged] and _source(lake)["status"] == "ok"
    assert set(json.loads(lake.files["Files/profiles/index.json"])["connections"]) == {CRM}
    assert cells["stored_profile"](lake, _request("plan", connection=ERP)["store"]) == (None, [damaged])
    with pytest.raises(AssertionError, match="the source was touched"):
        cells["run_profile"](lake, _request("plan", connection=ERP))


def test_the_store_refuses_a_request_whose_names_or_kinds_it_cannot_trust_before_writing_anything():
    cells, lake = _source_cells(), Lake()
    _measured(lake)
    refusals = [
        ({"details": {"type": "../../requests"}}, "cannot name a folder"),
        ({"connection": "../x"}, "cannot name a folder"),
        ({"contents": ["tables", "widgets"]}, "widgets"),
        ({"contents": []}, "or none"),
    ]
    for given, refused in refusals:
        request = _request("joins", joins=[])
        request["store"].update(given)
        with pytest.raises(ValueError, match=refused):
            cells["run_profile"](lake, request)
    assert not lake.delta and not any(path.startswith("Files/profiles") for path in lake.files)


def test_a_connection_whose_type_changed_keeps_one_folder_under_its_current_type():
    cells, lake = _source_cells(), Lake()
    _measured(lake)
    cells["run_profile"](lake, _request("joins", joins=[]))
    cells["run_profile"](lake, _request("joins", joins=[], kind="SQL"))
    assert not any(path.startswith("Files/profiles/AzureDataLakeStorage/") for path in [*lake.files, *lake.delta])
    assert _source(lake, kind="SQL")["contents"] == {kind: 0 for kind in KINDS}
    assert json.loads(lake.files["Files/profiles/index.json"])["connections"][CRM]["folder"] == f"Files/profiles/SQL/{CRM}"


class Checked:
    dialect = "spark"

    def query(self, sql):
        return [{"with_key": 4, "matched": 3, "f_keys": 3, "t_keys": 3, "duplicate_keys": 0, "blank_keys": 0, "f_keys_matched": 2}]


def test_the_files_route_fills_the_relationship_columns_both_routes_share_and_leaves_the_source_ones_empty():
    cells = _source_cells()
    request = cells["parse_request"](_request("joins", joins=[{"from": "Contact", "to": "Account", "from_columns": ["AccountID"], "origin": "suggested"}]))
    [planned] = cells["planned_joins"](request)
    planned["to_keys"] = planned["to"]
    types = {"contact": {"AccountID": "bigint"}, "account": {"AccountID": "int"}}
    row = cells["check_join"](Checked(), planned, {"contact": "v_contact", "account": "v_account"}, types)
    columns = {c for c, _ in cells["store_kinds"]()["relationships"]["columns"]}
    assert set(row) <= columns and row["origin"] == "suggested" and row["outcome"] == "checked"
    assert row["matched_rows"] == 3 and kit_result.coverage(row) == 0.666667 and kit_result.unmatched_keys(row) == 1 and row["type_mismatch"] is False
    assert row["to_duplicate_keys"] == 0 and columns - {"est_scan_bytes", "sampled_child_contained"} == set(row)
    skipped = cells["failed_join"](planned, "a side failed", "skipped")
    assert set(skipped) <= columns and skipped["outcome"] == "skipped"
    [requested] = cells["planned_joins"]({"joins": [{"from": "A", "to": "B", "from_columns": ["X"]}]})
    assert requested["origin"] == "requested"


@pytest.mark.parametrize(
    ("extra", "full_view", "expected"), [([], True, True), (["A"], True, False), ([None], True, False), ([" "], True, False), ([], False, False)]
)
def test_sampled_file_parent_needs_a_clean_full_column(extra, full_view, expected):
    cells = _source_cells()
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE orders (SKU TEXT)")
        db.execute("CREATE TABLE products (SKU TEXT)")
        db.executemany("INSERT INTO orders VALUES (?)", [("B",), ("B",)])
        db.executemany("INSERT INTO products VALUES (?)", [(v,) for v in ["A", "C", "B", *extra]])
        db.execute("CREATE VIEW products_sample AS SELECT SKU FROM products LIMIT 2")

        class Engine:
            dialect = "spark"

            def query(self, sql):
                assert full_view
                return [dict(row) for row in db.execute(sql.replace(" AS STRING)", " AS TEXT)"))]

        request = {"joins": [{"from": "orders", "from_columns": ["SKU"], "to": "products", "to_columns": ["SKU"]}]}
        tables = [{"source": "orders", "status": "ok"}, {"source": "products", "status": "ok"}]
        found = {
            "views": {"orders": "orders", "products": "products_sample", "products#keys": "products" if full_view else "products_sample"},
            "keys_full": {"products": full_view},
            "coltypes": {"orders": {"SKU": "string"}, "products": {"SKU": "string"}},
        }
        [row] = cells["run_joins"](Engine(), request, tables, found)
    assert (row.get("parent_key_verified") is True) is expected
    assert row["outcome"] == ("checked" if full_view else "skipped")
    if full_view:
        assert row["matched_rows"] == 2 and row["from_rows_with_key"] == 2
    reported = {"tables": [dict(t, item=t["source"], sampled=t["source"] == "products") for t in tables], "relationships": [row]}
    assert kit_result.verified_parents(reported) == ({("products", "SKU")} if expected else set())
    assert any(valid for _, valid, *_ in kit_result.joins(reported)) is expected


def _damaged_records(good):
    def without(key):
        return {k: v for k, v in good.items() if k != key}

    shapes = ["", '{"connection": "' + ERP, "[]", '"text"', "7", "{}", "null"]
    shapes += [json.dumps(without(key)) for key in ("connection", "name", "details", "refreshed_utc", "status", "contents")]
    wrong = [
        {"connection": 7},
        {"connection": CRM},
        {"name": ["ERP"]},
        {"details": "AzureDataLakeStorage"},
        {"details": {"type": "SQL"}},
        {"details": {}},
        {"refreshed_utc": 20261127},
        {"status": "failed"},
        {"status": None},
        {"contents": []},
        {"contents": ["tables"]},
        {"contents": {}},
        {"contents": {"tables": "0"}},
        {"contents": {"tables": -1}},
        {"contents": {"tables": True}},
        {"contents": {"widgets": 0}},
        {"attempt": {"status": "partial"}},
        {"attempt": []},
    ]
    return shapes + [json.dumps({**good, **change}) for change in wrong]


def test_a_neighbour_record_in_any_damaged_shape_is_skipped_and_named_and_never_fails_another_store():
    cells, lake = _source_cells(), Lake()
    _measured(lake, ERP)
    cells["run_profile"](lake, _request("joins", connection=ERP, joins=[], name="ERP silver"))
    path = f"Files/profiles/AzureDataLakeStorage/{ERP}/source.json"
    good = json.loads(lake.files[path])
    _measured(lake)
    for damaged in _damaged_records(good):
        lake.files[path] = damaged
        assert json.loads(cells["run_profile"](lake, _request("joins", joins=[])))["status"] == "ok", damaged
        assert _result(lake, "joins")["skipped"] == [path], damaged
        assert set(json.loads(lake.files["Files/profiles/index.json"])["connections"]) == {CRM}, damaged
        assert cells["stored_profile"](lake, _request("plan", connection=ERP)["store"]) == (None, [path]), damaged
        with pytest.raises(AssertionError, match="the source was touched"):
            cells["run_profile"](lake, _request("plan", connection=ERP))


def test_a_record_naming_a_version_the_store_lacks_is_not_reused_and_an_index_that_cannot_be_written_is_reported():
    cells, lake = _source_cells(), Lake()
    _measured(lake)
    cells["run_profile"](lake, _request("joins", joins=[]))
    path = f"Files/profiles/AzureDataLakeStorage/{CRM}/source.json"
    record = json.loads(lake.files[path])
    lake.files[path] = json.dumps({**record, "contents": {**record["contents"], "tables": 9}})
    assert cells["stored_profile"](lake, _request("plan")["store"]) == (None, [path])
    lake.failing = "index.json"
    head = json.loads(cells["run_profile"](lake, _request("joins", joins=[])))
    assert head["status"] == "ok" and "the write failed" in _result(lake, "joins")["index_error"]
    assert _source(lake)["contents"] == {kind: 1 for kind in KINDS}


def test_the_store_holds_only_what_was_measured_or_declared_and_the_rest_is_computed_where_read():
    stored = {kind: {c for c, _ in spec["columns"]} for kind, spec in _source_cells()["store_kinds"]().items()}
    computed = {"tables": {"column_count", "keys"}, "columns": {"rows", "null_pct"}, "keys": {"rows", "duplicates", "unique", "distinct_count"}}
    computed["relationships"] = {"match_rate", "unmatched_distinct_keys", "to_coverage", "orphan_rows"}
    assert all(not (stored[kind] & names) for kind, names in computed.items())
    row = {"from_rows_with_key": 10, "matched_rows": 7, "from_distinct_keys": 5, "to_keys_referenced": 4, "to_distinct_keys": 8}
    assert (kit_result.orphan_rows(row), kit_result.unmatched_keys(row), kit_result.coverage(row)) == (3, 1, 0.5)
    assert kit_result.coverage({"to_keys_referenced": 0, "to_distinct_keys": 0}) is None


def test_the_neighbour_step_cannot_fail_a_run_whatever_reading_or_listing_raises():
    cells, lake = _source_cells(), Lake()
    _measured(lake, ERP)
    cells["run_profile"](lake, _request("joins", connection=ERP, joins=[], name="ERP silver"))
    record = f"Files/profiles/AzureDataLakeStorage/{ERP}/source.json"
    _measured(lake)
    failures = [
        (record, PermissionError("permission denied"), [record], {CRM}),
        (record, IsADirectoryError("is a folder"), [record], {CRM}),
        (record, RuntimeError("the read threw"), [record], {CRM}),
        ("Files/profiles/AzureDataLakeStorage", OSError("listing failed"), ["Files/profiles/AzureDataLakeStorage"], None),
        ("Files/profiles", TimeoutError("listing timed out"), ["Files/profiles"], None),
    ]
    for path, error, named, indexed in failures:
        lake.raising = {path: error}
        lake.files.pop("Files/profiles/index.json", None)
        head = json.loads(cells["run_profile"](lake, _request("joins", joins=[])))
        result = _result(lake, "joins")
        assert head["status"] == "ok" and result["skipped"] == named, error
        assert result["stored"] == _source(lake) and [t["item"] for t in result["tables"]] == ["Account", "Contact"], error
        index = lake.files.get("Files/profiles/index.json")
        assert (index is None) if indexed is None else set(json.loads(index)["connections"]) == indexed, error


@pytest.mark.parametrize(
    ("source", "dates", "sample", "declared", "expected"),
    [
        ("Periods", ["2026-01-01", "2026-01-02"], False, [], True),
        ("Calendar", ["2026-01-01", "2026-01-01"], False, [], False),
        ("Periods", ["2026-01-01", None], False, [], False),
        ("Periods", ["2026-01-01", None], False, [["Day"]], False),
        ("Periods", ["2026-01-01", "2026-01-02", "2026-01-01"], True, [], True),
    ],
)
def test_date_keys_follow_the_observed_values_and_read_scope(source, dates, sample, declared, expected):
    cells = _source_cells()
    opts = {"key_pair_columns": 6, "listed_values": 10}
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE periods (Day DATE)")
        db.executemany("INSERT INTO periods VALUES (?)", [(value,) for value in dates])
        db.execute("CREATE VIEW preview AS SELECT Day FROM periods ORDER BY rowid LIMIT 2")

        class Engine:
            dialect = "spark"

            def columns(self, view):
                return [("Day", "date")]

            def query(self, sql):
                return [dict(row) for row in db.execute(sql.replace(" AS STRING)", " AS TEXT)"))]

        engine = Engine()
        view, rows = ("preview", 2) if sample else ("periods", len(dates))
        cols, _ = cells["profile_columns"](engine, view, rows, opts)
        keys = cells["find_keys"](engine, view, rows, cols, declared, opts)
        assert keys == ([{"columns": "Day"}] if expected else [])
        result = {"tables": [{"source": source, "status": "ok", "rows_profiled": rows, "sampled": sample}], "keys": [dict(k, source=source) for k in keys]}
        note = "unique in the sample of" if sample else "unique over"
        assert kit_result._key_notes(result, {}) == ([f"{source}: Day is {note} {rows} rows"] if expected else [])


@pytest.mark.parametrize("duplicate", [False, True])
def test_wide_file_finds_independent_keys_up_to_four_columns(duplicate):
    from itertools import product

    cells = _source_cells()
    dimensions = ["CompanyID", "OrderID", "LineID", "VersionID"]
    flags = ["Flag" + str(n) for n in range(74)]
    names = ["RowID", *dimensions, "Revision", *flags]
    records = list(product(range(2), repeat=5))
    if duplicate:
        records.append(records[0])
    cols = [
        {"column_name": name, "data_type": "int", "type_class": "numeric", "nulls": 0, "distinct_count": n, "distinct_exact": True}
        for name, n in zip(names, [len(records), 2, 2, 2, 4, 2, *([2] * len(flags))], strict=True)
    ]
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE orders (" + ", ".join(name + " INTEGER" for name in names) + ")")
        db.executemany(
            "INSERT INTO orders VALUES (" + ", ".join("?" for name in names) + ")",
            [(i, a, b, c, 2 * d + e, e, *([e] * len(flags))) for i, (a, b, c, d, e) in enumerate(records)],
        )

        class Engine:
            dialect = "spark"

            def query(self, sql):
                return [dict(row) for row in db.execute(sql)]

        declared = [*dimensions, "Revision"]
        table = {"item": "Orders"}
        keys = cells["find_keys"](Engine(), "orders", len(records), cols, [declared], {"key_pair_columns": 6}, table=table)
    assert "73 additional candidate columns outside that pool" in table["key_search_note"]
    found = {frozenset(row["columns"].split(",")) for row in keys}
    expected = {frozenset(["RowID"])}
    if not duplicate:
        expected.update([frozenset(dimensions), frozenset(declared)])
    assert found == expected


@pytest.mark.parametrize(
    ("dtype", "eligible"),
    [
        ("string", True),
        ("date", True),
        ("bigint", True),
        ("decimal(20,0)", True),
        ("numeric(20,0)", True),
        ("decimal(20,2)", False),
        ("numeric(20,2)", False),
        ("binary", False),
        ("double", False),
        ("timestamp", False),
        ("boolean", False),
        ("array<int>", False),
    ],
)
def test_automatic_file_key_type_eligibility(dtype, eligible):
    cells = _source_cells()
    assert cells["key_type"]({"data_type": dtype, "type_class": cells["file_type_class"](dtype)}) is eligible


class Counted(dict):
    dialect = "spark"

    def __missing__(self, key):
        return 3

    def query(self, sql):
        return [{"o": "1", "v": "A", "n": 3}] if " AS o," in sql else [self]


def _written(cells):
    table = cells["new_file_table"]({"name": "account", "item": "Account", "path": "Files/x", "format": "delta"})
    column = cells["file_column_row"](0, "AccountID", "int", "numeric", 3, True, {})
    keys = cells["find_keys"](Counted(), "v", 3, [{**column, "nulls": 0, "distinct_count": 3, "distinct_exact": True}], [], {"key_pair_columns": 2})
    listed = cells["add_top_values"](Counted(), "v", [{**column, "distinct_count": 1}], {"listed_values": 5})
    planned = cells["planned_joins"]({"joins": [{"from": "Contact", "to": "Account", "from_columns": ["AccountID"]}]})[0]
    planned["to_keys"] = planned["to"]
    types = {"contact": {"AccountID": "int"}, "account": {"AccountID": "int"}}
    joined = cells["check_join"](Checked(), planned, {"contact": "v", "account": "v"}, types)
    failed = cells["failed_join"](planned, "x", "failed")
    source = {"source"}
    return {
        "tables": set(table),
        "columns": set(column) | source,
        "keys": set(keys[0]) | source,
        "values": set(listed[0]) | source,
        "relationships": set(joined) | set(failed),
    }


def _source_written(catalog_root):
    cells, lake, run = _source_cells(), SourceLake(), "44444444-4444-4444-4444-444444444444-0123456789ab"
    drive_pipeline(cells, lake, _body(catalog_root, run, True, [PARENT]))
    measured = drive_pipeline(cells, lake, _body(catalog_root, run, False, [PARENT]))
    return {kind: {c for row in measured[kind] for c in row} for kind in KINDS}


def test_every_stored_column_is_written_by_a_route_and_read_by_the_cli_or_declared_a_catalog_fact(catalog_root):
    cells = _source_cells()
    stored = {kind: {c for c, _ in spec["columns"]} for kind, spec in cells["store_kinds"]().items()}
    files, source = _written(cells), _source_written(catalog_root)
    written = {kind: files[kind] | source[kind] for kind in KINDS}
    assert all(files[kind] <= stored[kind] and source[kind] <= stored[kind] for kind in KINDS), {k: (files[k] | source[k]) - stored[k] for k in KINDS}
    route = kit_names.route()["result"]
    reads = {
        kind: set(route[name].values())
        for kind, name in (("tables", "table"), ("columns", "column"), ("keys", "key"), ("relationships", "join"), ("values", "value"))
    }
    reads["tables"] |= set(route["item_source"].values())
    manifest = json.loads(config.data_root().joinpath("profiling", "shipped", "manifest.json").read_text())
    structure = manifest["structures"]["tabular"]
    facts = {kind: set(structure[kind].get("facts") or {}) for kind in stored}
    assert set(structure) == set(stored)
    for kind, columns in stored.items():
        assert columns <= written[kind], (kind, columns - written[kind])
        assert columns <= reads[kind] | facts[kind], (kind, columns - reads[kind] - facts[kind])
        assert facts[kind] <= columns - reads[kind], (kind, facts[kind] - (columns - reads[kind]))
        assert all(structure[kind]["holds"] and all(facts_text for facts_text in (structure[kind].get("facts") or {}).values()) for kind in stored)


def test_partial_commit_decides_from_a_single_read_of_the_prior_complete_record():
    cells, lake = _source_cells(), Lake()
    store = _request("plan")["store"]
    rows = {kind: [] for kind in store["contents"]}
    previous, _, _ = cells["commit_profile"](lake, store, rows, "ok")
    path = cells["record_path"](cells["source_folder"](store))
    read, reads = lake.read_text, []

    def read_once(rel):
        if rel == path:
            if reads:
                raise OSError("intermittent failure")
            reads.append(rel)
        return read(rel)

    lake.read_text = read_once
    record, attempt, _ = cells["commit_profile"](lake, store, rows, "partial")
    assert reads == [path] and record == dict(previous, attempt=attempt)
    assert attempt["status"] == "partial" and record["status"] == "ok"


@pytest.mark.parametrize("previous_version,attempt_version", [(None, "current"), ("current", None)])
def test_partial_attempt_only_certifies_its_own_content_versions(previous_version, attempt_version):
    cells, lake = _source_cells(), Lake()
    store = _request("plan")["store"]
    rows = {kind: [] for kind in store["contents"]}
    proof = cells["settings"]()["inventory_provenance"]
    marker = {proof["field"]: proof["current"]}
    previous, _, _ = cells["commit_profile"](lake, store, rows, "ok", marker if previous_version else {})
    record, attempt, _ = cells["commit_profile"](lake, store, rows, "partial", marker if attempt_version else {})
    assert record == dict(previous, attempt=attempt)
    assert (proof["field"] in attempt) == bool(attempt_version)
    assert attempt["contents"] != previous["contents"]


@pytest.mark.parametrize("evidence", ["complete", "missing", "unreadable", "extra bare object", "bare survivor", "unknown version"])
def test_legacy_inventory_requires_matching_retained_catalog_or_replans(catalog_root, evidence):
    cells, lake = _source_cells(), SourceLake()
    run = "44444444-4444-4444-4444-444444444444-0123456789ab"
    body = _body(catalog_root, run, True)
    drive_pipeline(cells, lake, body)
    measured = drive_pipeline(cells, lake, _body(catalog_root, run, False))
    record = measured["stored"]
    field = cells["settings"]()["inventory_provenance"]["field"]
    record.pop(field)
    if evidence == "unknown version":
        record[field] = "unknown"
    record_file = cells["record_path"](cells["source_folder"](body["store"]))
    lake.files[record_file] = json.dumps(record)
    catalog = next(path for path in lake.answers if path.endswith("/meta_tables.parquet"))
    if evidence == "missing":
        del lake.answers[catalog]
    elif evidence == "unreadable":
        lake.raising[cells["run_file"](run, "result")] = PermissionError("unavailable evidence")
    elif evidence in ("extra bare object", "bare survivor"):
        extra = dict(lake.answers[catalog][0], schema_name="", table_name="crm.Account")
        lake.answers[catalog].append(extra)
        if evidence == "bare survivor":
            tables = next(versions for path, versions in lake.delta.items() if path.endswith("/tables"))
            account = next(row for row in tables[record["contents"]["tables"]] if row["source"] == "crm.Account")
            account.update(schema_name="", object_name="crm.Account")
    lake.asked.clear()
    next_run = run[:-1] + "c"
    planned = drive_pipeline(cells, lake, _body(catalog_root, next_run, True))
    if evidence == "complete":
        assert planned[field] == cells["settings"]()["inventory_provenance"]["current"] and not lake.asked
    else:
        assert planned["stage"] == "planned" and "meta_tables" in lake.asked
        repaired = drive_pipeline(cells, lake, _body(catalog_root, next_run, False))
        lake.asked.clear()
        reused = drive_pipeline(cells, lake, _body(catalog_root, run[:-1] + "d", True))
        assert reused["tables"] == repaired["tables"] and not lake.asked
