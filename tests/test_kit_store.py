import json

import pytest

from spotultra import config, datafiles
from spotultra.core.kit import names as kit_names
from spotultra.core.kit import request as kit_request
from spotultra.core.kit import result as kit_result

CRM = "11111111-1111-1111-1111-111111111111"
ERP = "22222222-2222-2222-2222-222222222222"
KINDS = ["tables", "columns", "keys", "relationships", "values"]


def _cells():
    home = config.data_root().joinpath(*datafiles.PROFILING_KIT_FOLDER)
    rules = kit_names.notebook()
    data = {p.stem: json.loads(p.read_text()) for p in (home / rules["folders"]["kit"]).glob("*.json")}
    found = {"KIT_DATA": data}
    for name in ("common.py", "file_route.py", "store.py"):
        exec(compile((home / rules["folders"]["cells"] / name).read_text(), name, "exec"), found)
    return found


class Lake:
    def __init__(self):
        self.files, self.delta, self.failing, self.raising = {}, {}, None, {}

    def read_text(self, rel):
        if rel in self.raising:
            raise self.raising[rel]
        return self.files.get(rel)

    def put_file(self, rel, text):
        if self.failing and rel.endswith("/" + self.failing):
            raise RuntimeError("the write failed")
        self.files[rel] = text

    def write_rows(self, rel, schema, rows):
        if self.failing and rel.endswith("/" + self.failing):
            raise RuntimeError("the write failed")
        self.delta.setdefault(rel, []).append([{c: r.get(c) for c, _ in schema} for r in rows])
        return len(self.delta[rel]) - 1

    def read_rows(self, rel, version, order):
        rows = list(self.delta[rel][version])
        for column, ascending in reversed(order):
            rows.sort(key=lambda r: (r[column] is not None, r[column]), reverse=not ascending)
        return rows

    def folders(self, rel):
        if rel in self.raising:
            raise self.raising[rel]
        prefix = rel + "/"
        held = [k[len(prefix) :] for k in [*self.files, *self.delta] if k.startswith(prefix)]
        return sorted({k.split("/")[0] for k in held if "/" in k})

    def remove(self, rel):
        prefix = rel + "/"
        self.files = {k: v for k, v in self.files.items() if not k.startswith(prefix)}
        self.delta = {k: v for k, v in self.delta.items() if not k.startswith(prefix)}

    def __getattr__(self, name):
        raise AssertionError(f"the source was touched: {name}")


def _request(step, connection=CRM, refresh=False, joins=None, name="CRM silver", kind="AzureDataLakeStorage", kinds=KINDS):
    details = {"type": kind, "path": f"https://onelake.dfs.fabric.microsoft.com/w/i/Files/{name}"}
    held = kit_request.store(connection, name, details, kinds)
    settings = {"budget": {}, "options": {}}
    return kit_request.body(kit_request.run_id(connection, step), "ws", "lh", connection, "Files/x", settings, held, step == "plan", refresh, joins)


def _measured(lake, connection=CRM, status="ok", rows=3):
    result = {
        "status": status,
        "tables": [
            {"source": "contact", "item": "Contact", "status": "failed" if status == "partial" else "ok", "rows_total": 4},
            {"source": "account", "item": "Account", "status": "ok", "rows_total": rows},
        ],
        "columns": [{"source": "account", "ordinal": 2, "column_name": "Status"}, {"source": "account", "ordinal": 1, "column_name": "AccountID"}],
        "keys": [{"source": "account", "columns": "AccountID"}],
        "values": [
            {"source": "account", "column_name": "Status", "value": "I", "count": 1},
            {"source": "account", "column_name": "Status", "value": "A", "count": 2},
        ],
    }
    lake.files[kit_request.result_file(kit_request.run_id(connection, "measure"))] = json.dumps(result)


def _result(lake, step, connection=CRM):
    return json.loads(lake.files[kit_request.result_file(kit_request.run_id(connection, step))])


def _source(lake, connection=CRM, kind="AzureDataLakeStorage"):
    return json.loads(lake.files[f"Files/profiles/{kind}/{connection}/source.json"])


def _rows(lake, step):
    return {t["item"]: t["rows_total"] for t in _result(lake, step)["tables"]}


def test_relate_and_store_writes_each_kind_then_source_json_then_the_index():
    cells, lake = _cells(), Lake()
    _measured(lake)
    cells["run_profile"](lake, _request("joins", joins=[]))
    record = _source(lake)
    assert record["contents"] == {kind: 0 for kind in KINDS} and record["status"] == "ok" and record["refreshed_utc"]
    assert record["connection"] == CRM and record["name"] == "CRM silver" and record["details"]["type"] == "AzureDataLakeStorage"
    index = json.loads(lake.files["Files/profiles/index.json"])
    assert index == {"connections": {CRM: {"name": "CRM silver", "details": record["details"], "folder": f"Files/profiles/AzureDataLakeStorage/{CRM}"}}}
    result = _result(lake, "joins")
    assert result["stored"] == record and [t["item"] for t in result["tables"]] == ["Account", "Contact"]
    assert [c["column_name"] for c in result["columns"]] == ["AccountID", "Status"] and [v["value"] for v in result["values"]] == ["A", "I"]
    assert set(result["columns"][0]) == {c for c, _ in cells["store_kinds"]()["columns"]["columns"]} and "top_values_json" not in result["columns"][0]


def test_a_stored_profile_is_returned_by_the_plan_pass_without_touching_the_source_unless_refreshed():
    cells, lake = _cells(), Lake()
    _measured(lake)
    cells["run_profile"](lake, _request("joins", joins=[]))
    head = json.loads(cells["run_profile"](lake, _request("plan")))
    assert head["status"] == "ok" and _result(lake, "plan") == {**_result(lake, "joins"), **head}
    with pytest.raises(AssertionError, match="the source was touched"):
        cells["run_profile"](lake, _request("plan", refresh=True))
    with pytest.raises(AssertionError, match="the source was touched"):
        cells["run_profile"](lake, _request("plan", connection=ERP))


def test_a_run_failing_part_way_leaves_the_last_complete_profile_whole():
    cells, lake = _cells(), Lake()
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
    cells, lake = _cells(), Lake()
    _measured(lake)
    _measured(lake, ERP, "partial")
    cells["run_profile"](lake, _request("joins", joins=[]))
    cells["run_profile"](lake, _request("joins", connection=ERP, joins=[], name="ERP silver"))
    assert set(json.loads(lake.files["Files/profiles/index.json"])["connections"]) == {CRM, ERP}
    assert _source(lake, ERP)["status"] == "partial" and _source(lake)["status"] == "ok"
    assert json.loads(cells["run_profile"](lake, _request("plan", connection=ERP)))["status"] == "partial"


def test_a_measure_that_failed_whole_is_not_stored():
    cells, lake = _cells(), Lake()
    _measured(lake, status="failed")
    head = json.loads(cells["run_profile"](lake, _request("joins", joins=[])))
    assert head["status"] == "failed" and "stored" not in _result(lake, "joins") and not lake.delta
    assert not any(path.startswith("Files/profiles") for path in lake.files)


def test_a_partial_refresh_keeps_the_complete_profile_and_records_the_attempt_beside_it():
    cells, lake = _cells(), Lake()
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
    cells, lake = _cells(), Lake()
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
    cells, lake = _cells(), Lake()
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
    cells, lake = _cells(), Lake()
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
    cells, lake = _cells(), Lake()
    _measured(lake)
    cells["run_profile"](lake, _request("joins", joins=[]))
    cells["run_profile"](lake, _request("joins", joins=[], kind="SQL"))
    assert not any(path.startswith("Files/profiles/AzureDataLakeStorage/") for path in [*lake.files, *lake.delta])
    assert _source(lake, kind="SQL")["contents"] == {kind: 0 for kind in KINDS}
    assert json.loads(lake.files["Files/profiles/index.json"])["connections"][CRM]["folder"] == f"Files/profiles/SQL/{CRM}"


class Checked:
    dialect = "spark"

    def query(self, sql):
        return [{"with_key": 4, "matched": 3, "f_keys": 3, "t_keys": 3, "f_keys_matched": 2}]


def test_the_files_route_fills_the_relationship_columns_both_routes_share_and_leaves_the_source_ones_empty():
    cells = _cells()
    request = cells["parse_request"](_request("joins", joins=[{"from": "Contact", "to": "Account", "from_columns": ["AccountID"], "origin": "suggested"}]))
    [planned] = cells["planned_joins"](request)
    planned["to_keys"] = planned["to"]
    types = {"contact": {"AccountID": "bigint"}, "account": {"AccountID": "int"}}
    row = cells["check_join"](Checked(), planned, {"contact": "v_contact", "account": "v_account"}, types)
    columns = {c for c, _ in cells["store_kinds"]()["relationships"]["columns"]}
    assert set(row) <= columns and row["origin"] == "suggested" and row["outcome"] == "checked"
    assert row["matched_rows"] == 3 and kit_result.coverage(row) == 0.666667 and kit_result.unmatched_keys(row) == 1 and row["type_mismatch"] is False
    assert columns - {"to_duplicate_keys", "est_scan_bytes"} == set(row)
    skipped = cells["failed_join"](planned, "a side failed", "skipped")
    assert set(skipped) <= columns and skipped["outcome"] == "skipped"
    [requested] = cells["planned_joins"]({"joins": [{"from": "A", "to": "B", "from_columns": ["X"]}]})
    assert requested["origin"] == "requested"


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
    cells, lake = _cells(), Lake()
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
    cells, lake = _cells(), Lake()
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
    stored = {kind: {c for c, _ in spec["columns"]} for kind, spec in _cells()["store_kinds"]().items()}
    computed = {"tables": {"column_count", "keys"}, "columns": {"rows", "null_pct"}, "keys": {"rows", "duplicates", "unique", "distinct_count"}}
    computed["relationships"] = {"match_rate", "unmatched_distinct_keys", "to_coverage", "orphan_rows"}
    assert all(not (stored[kind] & names) for kind, names in computed.items())
    row = {"from_rows_with_key": 10, "matched_rows": 7, "from_distinct_keys": 5, "to_keys_referenced": 4, "to_distinct_keys": 8}
    assert (kit_result.orphan_rows(row), kit_result.unmatched_keys(row), kit_result.coverage(row)) == (3, 1, 0.5)
    assert kit_result.coverage({"to_keys_referenced": 0, "to_distinct_keys": 0}) is None


def test_the_neighbour_step_cannot_fail_a_run_whatever_reading_or_listing_raises():
    cells, lake = _cells(), Lake()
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
    from test_kit_source import PARENT, SourceLake, _body, _pipeline, _source_cells

    cells, lake, run = _source_cells(), SourceLake(), "44444444-4444-4444-4444-444444444444-0123456789ab"
    _pipeline(cells, lake, _body(catalog_root, run, True, [PARENT]))
    measured = _pipeline(cells, lake, _body(catalog_root, run, False, [PARENT]))
    return {kind: {c for row in measured[kind] for c in row} for kind in KINDS}


def test_every_stored_column_is_written_by_a_route_and_read_by_the_cli_or_declared_a_catalog_fact(catalog_root):
    cells = _cells()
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
    cells, lake = _cells(), Lake()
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
