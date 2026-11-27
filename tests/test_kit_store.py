import json

import pytest

from spotultra import config, datafiles
from spotultra.core.kit import names as kit_names
from spotultra.core.kit import request as kit_request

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
        self.files, self.delta, self.failing = {}, {}, None

    def read_text(self, rel):
        return self.files.get(rel)

    def put_file(self, rel, text):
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
        prefix = rel + "/"
        held = [k[len(prefix) :] for k in [*self.files, *self.delta] if k.startswith(prefix)]
        return sorted({k.split("/")[0] for k in held if "/" in k})

    def __getattr__(self, name):
        raise AssertionError(f"the source was touched: {name}")


def _request(step, connection=CRM, refresh=False, joins=None, name="CRM silver"):
    details = {"type": "AzureDataLakeStorage", "path": f"https://onelake.dfs.fabric.microsoft.com/w/i/Files/{name}"}
    held = kit_request.store(connection, name, details, KINDS)
    settings = {"budget": {}, "options": {}}
    return kit_request.body(kit_request.run_id(connection, step), "ws", "lh", connection, "Files/x", settings, held, step == "plan", refresh, joins)


def _measured(lake, connection=CRM, status="ok", rows=3):
    result = {
        "status": status,
        "tables": [
            {"source": "contact", "item": "Contact", "status": "ok", "rows_total": 4},
            {"source": "account", "item": "Account", "status": "ok", "rows_total": rows},
        ],
        "columns": [{"source": "account", "ordinal": 2, "column_name": "Status"}, {"source": "account", "ordinal": 1, "column_name": "AccountID"}],
        "keys": [{"source": "account", "columns": "AccountID", "unique": True, "rows": rows}],
        "values": [
            {"source": "account", "column_name": "Status", "value": "I", "count": 1},
            {"source": "account", "column_name": "Status", "value": "A", "count": 2},
        ],
    }
    lake.files[kit_request.result_file(kit_request.run_id(connection, "measure"))] = json.dumps(result)


def _result(lake, step, connection=CRM):
    return json.loads(lake.files[kit_request.result_file(kit_request.run_id(connection, step))])


def _source(lake, connection=CRM):
    return json.loads(lake.files[f"Files/profiles/AzureDataLakeStorage/{connection}/source.json"])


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
