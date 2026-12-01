import json
from urllib.parse import parse_qs, quote, urlencode

import pytest
from exchange_test_support import drive
from kit_test_support import SQL, WS, _add_user, _body, _fabric, _source
from protocol_test_support import Workshop

from spotultra.core import connection
from spotultra.core.project import DISCOVERY_DIR, WORK_DIR
from spotultra.exchange import layout


def descriptor():
    return {
        "style": "json_pages",
        "sink": "binary",
        "name": "workshop",
        "description": "Read equipment metadata.",
        "access": "Fabric HTTP connection with inventory and size read permissions.",
        "projection": "Only native field names and types are retained; ordering is unavailable.",
        "metadata": {
            "request": {"path": "assets/catalog", "query": {"view": "schema"}},
            "items": ["response", "assets"],
            "id": ["ref"],
            "fields": {"items": ["props"], "name": ["key"], "type": ["shape"]},
            "paging": {"cursor": ["after"], "parameter": "resume", "missing_is_end": False},
        },
        "count": {
            "request": {"path": "metrics", "query": {"asset": "{id}"}},
            "when": {"path": ["stats"], "equals": "available"},
            "value": ["samples", "total"],
            "kind": "measured",
        },
    }


def test_discover_native_pages_approval_counts_partial_and_reuse(catalog_root, tenant, capsys):
    given = {**SQL, "connectionDetails": {"type": "WorkshopHttp", "path": "fixture/workshop"}}
    _fabric(tenant, given)
    _source(tenant, capsys, given, "Equipment")
    api = Workshop()
    tenant.kit = api.pipeline
    cmd = ["connection", "discover", given["id"], "--workspace", WS]
    code, _, err = drive(cmd, tenant, capsys, authorize=False)
    assert code != 0 and not api.calls, err
    reg = {"source": "workshop", "slot": {"transport": "http_get"}, "structure": "tabular", "proven": False}
    _add_user(catalog_root, "workshop", descriptor(), given["connectionDetails"]["type"], reg)
    code, _, err = drive(["profile-source", "check", "workshop"], tenant, capsys)
    assert code == 0, err

    def plan(fresh):
        code, paused, err = drive(cmd + (["--refresh"] if fresh else []), tenant, capsys, authorize=False)
        if code == 0 and "--authorized-by-user" in paused.get("needs_user", {}).get("then", []):
            code, paused, err = drive(paused["needs_user"]["then"][1:], tenant, capsys, authorize=False)
        assert code == 0, err
        assert "--approved-by-user" in paused["needs_user"]["then"]
        return paused["needs_user"]["then"][1:]

    def finish(words):
        code, result, err = drive(words, tenant, capsys, authorize=False)
        assert code == 0, err
        return result

    def profile():
        path = connection.home(catalog_root, given["id"]) / WORK_DIR / DISCOVERY_DIR / layout.names()["work_files"]["profile_json"]
        return json.loads(path.read_text())

    approved = plan(True)
    assert [p for p, _ in api.calls] == ["assets/catalog", "assets/catalog"]
    assert finish(approved)["status"] == "ok"
    assert [q["asset"][0] for p, q in api.calls if p == "metrics"] == ["rack.a", "rack/a"]
    first = profile()
    assert {r["name"]: r["rows"] for r in first["tables"]} == {"rack.a": 17, "rack/a": 0, "third": None}
    assert all(r["columns"][0]["native_type"] == "float" and r["columns"][0]["distinct"] is None for r in first["tables"])
    assert {r["name"]: r["count_kind"] for r in first["tables"]} == {"rack.a": "measured", "rack/a": "measured", "third": "unavailable"}
    assert "ordering is unavailable" in str(first["notes"])
    api.calls.clear()
    assert finish(plan(False))["status"] == "ok" and not api.calls and profile() == first
    api.token = "fresh +&? token"
    approved = plan(True)
    api.bad = "count"
    assert finish(approved)["status"] == "partial"
    assert {r["name"]: (r["rows"], r["count_supported"]) for r in profile()["tables"]} == {
        "rack.a": (None, True),
        "rack/a": (None, True),
        "third": (None, False),
    }
    api.calls.clear()
    assert finish(plan(False))["status"] == "ok" and not api.calls and profile() == first
    api.bad = "page"
    code, _, err = drive([*cmd, "--refresh"], tenant, capsys)
    assert code != 0 and "incomplete" in err
    api.bad = None
    assert finish(plan(True))["status"] == "ok" and profile() == first


@pytest.mark.parametrize("path", ["../outside", "https://example.test/catalog", "/inventory", "items/{id}"])
def test_definition_rejects_non_relative_inventory(catalog_root, tenant, capsys, path):
    spec = descriptor()
    spec["metadata"]["request"]["path"] = path
    _add_user(
        catalog_root, "workshop", spec, "WorkshopHttp", {"source": "workshop", "slot": {"transport": "http_get"}, "structure": "tabular", "proven": False}
    )
    code, _, err = drive(["profile-source", "check", "workshop"], tenant, capsys)
    assert code != 0 and "relative path segment" in err


def test_runtime_binds_approved_limits_and_returns_partial_on_repeat_cursor(catalog_root):
    api = Workshop()
    req = _body(catalog_root, "fixture", True, refresh=True)
    req["source"]["resolved"] = descriptor()
    assert api.pipeline(req)["stage"] == "planned"
    req["budget"]["size_only"] = False
    req["budget"]["max_inventory_objects"] += 1
    with pytest.raises(ValueError, match="plan"):
        api.pipeline(req)
    assert [p for p, _ in api.calls] == ["assets/catalog", "assets/catalog"]
    req["budget"]["size_only"] = True
    req["run_id"] = "repeat"
    api.get = lambda item: json.dumps({"response": {"assets": []}, "after": "same"})
    attempt = api.pipeline(req)
    assert attempt["status"] == "partial" and attempt["protocol_error"]


def test_unreadable_page_and_partial_only_version_retry(catalog_root):
    api = Workshop()
    req = _body(catalog_root, "limited", True, refresh=True)
    req["source"]["resolved"] = descriptor()
    read = api.lake.protocol_reply

    def unreadable_page(path):
        if "inventory_1" in path:
            raise MemoryError
        return read(path)

    api.lake.protocol_reply = unreadable_page
    attempt = api.pipeline(req)
    assert attempt["status"] == "partial" and attempt["stored"]["status"] == "partial"
    req["run_id"], req["refresh"] = "retry", False
    assert req["source"]["name"] in attempt["protocol_error"]
    assert "inventory_1" in attempt["protocol_error"] and "MemoryError" in attempt["protocol_error"]
    assert "Retained 2 discovered objects and 0 row counts" in attempt["protocol_error"]
    api.lake.protocol_reply = read
    assert api.pipeline(req)["stage"] == "planned"
    req["budget"]["size_only"] = False
    complete = api.pipeline(req)
    assert complete["status"] == "ok" and complete["stored"]["contents"] != attempt["stored"]["contents"]
    proof = api.cells["settings"]()["inventory_provenance"]
    assert complete["stored"][proof["field"]] == complete[proof["field"]] == proof["opaque"]
    assert complete["stored"]["protocol_signature"] == complete["protocol_signature"]
    assert proof["field"] not in attempt["stored"]
    api.calls.clear()
    req["budget"]["size_only"], req["run_id"] = True, "reuse"
    reused = api.pipeline(req)
    assert reused["stored"] == complete["stored"] and reused[proof["field"]] == proof["opaque"] and not api.calls
    req["source"]["resolved"]["metadata"]["request"]["query"]["view"] = "other"
    req["run_id"] = "changed"
    assert api.pipeline(req)["stage"] == "planned" and api.calls


@pytest.mark.parametrize(("kind", "calls"), [("measured", 0), ("estimated", 2), ("declared", 2)])
def test_exact_count_setting_preserves_other_count_kinds(catalog_root, kind, calls):
    api = Workshop()
    req = _body(catalog_root, "count_kinds", True, refresh=True)
    spec = descriptor()
    spec["count"]["kind"] = kind
    req["source"]["resolved"] = spec
    req["budget"]["exact_row_count"] = False
    plan = api.pipeline(req)
    assert plan["measure_pass"]["by_kind"]["row_count"] == calls
    req["budget"]["size_only"] = False
    result = api.pipeline(req)
    assert len([p for p, _ in api.calls if p == "metrics"]) == calls
    assert {r["strategy"] for r in result["tables"]} == {"unavailable", kind if calls else "disabled"}


@pytest.mark.parametrize("objects", [180, 200, 256, 257])
def test_discovery_finishes_admitted_count_requests(catalog_root, tenant, capsys, objects):
    given = {**SQL, "connectionDetails": {"type": "WorkshopHttp", "path": "fixture/workshop"}}
    _fabric(tenant, given)
    _source(tenant, capsys, given, "Equipment")
    api = Workshop()
    counted = []

    def reply(item):
        if item["path"] == "assets/catalog":
            rows = [{"ref": str(i), "stats": "available", "props": []} for i in range(objects)]
            return json.dumps({"response": {"assets": rows}, "after": None})
        identity = int(parse_qs(item["query"])["asset"][0])
        counted.append(identity)
        return json.dumps({"samples": {"total": identity}})

    api.get = reply
    tenant.kit = api.pipeline
    reg = {"source": "workshop", "slot": {"transport": "http_get"}, "structure": "tabular", "proven": False}
    _add_user(catalog_root, "workshop", descriptor(), given["connectionDetails"]["type"], reg)
    cmd = ["connection", "discover", given["id"], "--workspace", WS, "--refresh"]
    code, pause, err = drive(cmd, tenant, capsys, authorize=False)
    if code == 0 and "--authorized-by-user" in pause["needs_user"]["then"]:
        code, pause, err = drive(pause["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert not counted

    def stored_tables():
        record = next(json.loads(text) for path, text in api.lake.files.items() if path.endswith("/source.json"))
        versions = next(data for path, data in api.lake.delta.items() if path.endswith("/tables"))
        return record["status"], versions[record["contents"]["tables"]]

    assert code == 0 and f"{objects} row_count" in pause["needs_user"]["text"], err
    assert "--approved-by-user" in pause["needs_user"]["then"]
    code, result, err = drive(pause["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert (code, len(counted)) == (0, objects), err
    assert result["status"] == "ok" and counted == list(range(objects))
    status, tables = stored_tables()
    assert status == "ok" and {row["source"]: row["rows_total"] for row in tables} == {str(i): i for i in range(objects)}


def test_inventory_limit_preserves_only_admitted_objects(catalog_root):
    api = Workshop()
    req = _body(catalog_root, "limited_inventory", True, refresh=True)
    req["source"]["resolved"] = descriptor()
    req["budget"].update(max_inventory_objects=2, sample_rows=1)
    result = api.pipeline(req)
    assert result["status"] == result["stored"]["status"] == "partial"
    assert {row["source"] for row in result["tables"]} == {"rack.a", "rack/a"}
    assert "2 objects" in result["protocol_error"]


@pytest.mark.parametrize("extra", [0, 1, 2])
def test_encoded_request_size_matches_notebook(catalog_root, tenant, capsys, extra):
    api = Workshop()
    limit = 512
    settings = catalog_root / "_settings/discovery.yaml"
    settings.write_text(settings.read_text().replace("  budget:", f"  budget:\n    request_bytes: {limit}"))
    spec = descriptor()
    size = limit - len("p?q=")
    req = {"path": "p", "query": {"q": "/" * (size // len("%2F")) + "a" * (size % len("%2F") + extra)}}
    spec["metadata"]["request"] = req
    _add_user(
        catalog_root, "workshop", spec, "WorkshopHttp", {"source": "workshop", "slot": {"transport": "http_get"}, "structure": "tabular", "proven": False}
    )
    code, _, err = drive(["profile-source", "check", "workshop"], tenant, capsys)
    if extra:
        assert code != 0 and "request size" in err
        with pytest.raises(ValueError):
            api.cells["protocol_request"](req, limit)
    else:
        assert code == 0, err
        path, query = api.cells["protocol_request"](req, limit)
        assert len(f"{path}?{query}") == limit


@pytest.mark.parametrize("explicit_limit", [None, 8192])
def test_large_encoded_projection_obeys_the_operator_budget(catalog_root, tenant, capsys, explicit_limit):
    spec = descriptor()
    value = ",".join(f"café_{i}" for i in range(650))
    query = {"projection": value}
    assert len(value.encode()) == 6389 and len(urlencode(query, quote_via=quote).encode()) == 10298
    spec["metadata"]["request"]["query"] = query
    reg = {"source": "workshop", "slot": {"transport": "http_get"}, "structure": "tabular", "proven": False}
    given = {**SQL, "connectionDetails": {"type": "WorkshopHttp", "path": "fixture/workshop"}}
    _fabric(tenant, given)
    _source(tenant, capsys, given, "Equipment")
    _add_user(catalog_root, "workshop", spec, "WorkshopHttp", reg)
    if explicit_limit:
        settings = catalog_root / "_settings/discovery.yaml"
        settings.write_text(settings.read_text().replace("  budget:", f"  budget:\n    request_bytes: {explicit_limit}"))
    api = Workshop()
    tenant.kit = api.pipeline
    check, _, message = drive(["profile-source", "check", "workshop"], tenant, capsys)
    code, result, err = drive(["connection", "discover", given["id"], "--workspace", WS, "--refresh"], tenant, capsys)
    if explicit_limit:
        assert check == code == 2 and "request size" in message and "request size" in err and not api.calls
    else:
        assert check == code == 0 and result["status"] == "ok", err
        assert api.calls[0][1]["projection"] == [value]


def test_partial_refresh_keeps_source_and_versions_with_their_own_attempt(catalog_root):
    api = Workshop()

    def request(run, path, refresh=True):
        req = _body(catalog_root, run, True, refresh=refresh)
        req["source"]["resolved"] = descriptor()
        req["store"]["name"] = path
        req["store"]["details"] = dict(req["store"]["details"], path=path)
        return req

    a = request("complete_a", "catalog/a")
    assert api.pipeline(a)["stage"] == "planned"
    a["budget"]["size_only"] = False
    complete = api.pipeline(a)
    previous = complete["stored"]
    b = request("partial_b", "catalog/b")
    assert api.pipeline(b)["stage"] == "planned"
    b["budget"]["size_only"] = False
    api.bad = "count"
    partial = api.pipeline(b)
    record = partial["stored"]
    assert partial["status"] == "partial"
    attempt = record["attempt"]
    assert record == dict(previous, attempt=attempt)
    assert attempt["details"] == b["store"]["details"] and attempt["name"] == "catalog/b"
    assert attempt["protocol_signature"] == partial["protocol_signature"] != previous["protocol_signature"]
    proof = api.cells["settings"]()["inventory_provenance"]
    assert attempt[proof["field"]] == previous[proof["field"]] == proof["opaque"]
    assert set(attempt["contents"].values()) == {1} and set(previous["contents"].values()) == {0}
    api.calls.clear()
    reused = api.pipeline(request("reuse_a", "catalog/a", refresh=False))
    assert not api.calls and reused["stored"] == record and reused["tables"] == complete["tables"]
    api.bad = None
    assert api.pipeline(request("retry_b", "catalog/b", refresh=False))["stage"] == "planned" and api.calls

    folder = api.cells["source_folder"](a["store"])
    path = api.cells["record_path"](folder)
    api.lake.files[path] = json.dumps(dict(record, details=b["store"]["details"]))
    api.calls.clear()
    assert api.pipeline(request("repair_a", "catalog/a", refresh=False))["stage"] == "planned" and api.calls


def test_over_limit_continuation_finishes_partial_and_reuses_last_complete(catalog_root):
    api = Workshop()
    req = _body(catalog_root, "previous", True, refresh=True)
    req["budget"]["request_bytes"] = 8192
    spec = descriptor()
    spec["metadata"]["request"]["query"]["view"] = "a" * 7000
    req["source"]["resolved"] = spec
    assert api.pipeline(req)["stage"] == "planned"
    req["budget"]["size_only"] = False
    previous = api.pipeline(req)
    req["run_id"], req["budget"]["size_only"] = "over_limit", True
    api.token = "/" * 600
    api.calls.clear()
    attempt = api.pipeline(req)
    assert len(api.calls) == 1 and attempt["stage"] == "done" and attempt["status"] == "partial"
    state = api.cells["read_json"](api.lake, api.cells["run_file"]("over_limit", "state"))
    assert state["stage"] == "done" and state["pending"] == [] and state["answered"] == 1
    assert api.cells["read_json"](api.lake, api.cells["run_file"]("over_limit", "next")) == []
    assert attempt["stored"]["contents"] == previous["stored"]["contents"] and attempt["stored"]["attempt"]["status"] == "partial"
    api.calls.clear()
    assert api.pipeline(req) == attempt and not api.calls
    req["run_id"], req["refresh"] = "reuse_previous", False
    assert api.pipeline(req)["tables"] == previous["tables"] and not api.calls


@pytest.mark.parametrize("limiting_budget", ["max_scan_bytes_per_source", "max_scan_bytes_total"])
def test_protocol_inventory_and_counts_complete_above_scan_budget(catalog_root, limiting_budget):
    api = Workshop()
    req = _body(catalog_root, "small_scan_budget", True, refresh=True)
    req["source"]["resolved"] = descriptor()
    req["budget"].update(sample_rows=1)
    req["budget"][limiting_budget] = 1
    plan = api.pipeline(req)
    assert plan["stage"] == "planned" and plan["protocol_plan"]["inventory_bytes"] > 1
    assert "remaining_bytes" not in plan["protocol_plan"]
    assert [path for path, _ in api.calls] == ["assets/catalog", "assets/catalog"]
    req["budget"]["size_only"] = False
    result = api.pipeline(req)
    assert result["status"] == "ok"
    assert {row["source"]: row["rows_total"] for row in result["tables"]} == {"rack.a": 17, "rack/a": 0, "third": None}


def test_public_discovery_follows_large_inventory_within_configured_budgets(catalog_root, tenant, capsys):
    given = {**SQL, "connectionDetails": {"type": "DeepInventory", "path": "fixture/deep"}}
    _fabric(tenant, given)
    _source(tenant, capsys, given, "Deep inventory")
    spec = descriptor()
    spec.pop("count")
    selector = [f"level{i}" for i in range(20)]
    spec["metadata"]["items"] = selector
    _add_user(
        catalog_root, "workshop", spec, "DeepInventory", {"source": "workshop", "slot": {"transport": "http_get"}, "structure": "tabular", "proven": False}
    )
    api = Workshop()
    tenant.kit = api.pipeline
    pages = 65
    tokens = [str(i) + "x" * 3000 for i in range(pages)]
    seen = []
    long_id = "first" * 600
    fields = [{"key": f"field{i}", "shape": "scalar"} for i in range(1025)]
    fields[0]["key"] += "x" * 2500
    fields[0]["shape"] += "y" * 2500

    def read(item):
        index = len(seen)
        query = parse_qs(item["query"])
        assert query.get("resume") == ([tokens[index - 1]] if index else None)
        rows = [{"ref": long_id if index == 0 and j == 0 else f"{index}.{j}", "props": fields if index == 0 and j == 0 else []} for j in range(4)]
        node = rows
        for key in reversed(selector):
            node = {key: node}
        node["after"] = tokens[index] if index + 1 < pages else None
        if index < 4:
            node["padding"] = "p" * (1024 * 1024 + 1)
        reply = json.dumps(node)
        seen.append(len(reply.encode()))
        return reply

    api.get = read
    code, result, err = drive(["connection", "discover", given["id"], "--workspace", WS, "--refresh"], tenant, capsys)
    assert code == 0 and result["status"] == "ok", err
    assert len(seen) == pages and sum(seen) > 4 * 1024 * 1024 and min(seen[:4]) > 1024 * 1024
    tables = next(versions[0] for path, versions in api.lake.delta.items() if path.endswith("/tables"))
    columns = next(versions[0] for path, versions in api.lake.delta.items() if path.endswith("/columns"))
    assert len(tables) == 260 and long_id in {t["source"] for t in tables}
    assert len(columns) == 1025 and {c["column_name"]: c["data_type"] for c in columns}[fields[0]["key"]] == fields[0]["shape"]


@pytest.mark.parametrize(("count", "status"), [(2**63 - 1, "ok"), (2**63, "partial")])
def test_count_uses_profile_store_long_representation(catalog_root, count, status):
    api = Workshop()
    req = _body(catalog_root, "long_count", True, refresh=True)
    req["source"]["resolved"] = descriptor()
    assert api.pipeline(req)["stage"] == "planned"
    api.get = lambda item: json.dumps({"samples": {"total": count}})
    req["budget"]["size_only"] = False
    result = api.pipeline(req)
    assert result["status"] == status
    if status == "partial":
        assert "64-bit rows_total" in result["protocol_error"] and all(row["rows_total"] is None for row in result["tables"])
    else:
        assert [row["rows_total"] for row in result["tables"] if row["rows_total"] is not None] == [count, count]


def test_protocol_request_budget_is_independent_of_batch_and_oversize_object_does_not_block_others(catalog_root):
    api = Workshop()
    req = _body(catalog_root, "independent-size", True, refresh=True)
    req["source"]["resolved"] = descriptor()
    obj = "long" + "a" * 400
    original = api.get

    def get(item):
        if item["path"] == "assets/catalog":
            return json.dumps({"response": {"assets": [{"ref": name, "stats": "available", "props": []} for name in ["rack.a", obj]]}, "after": None})
        return original(item)

    api.get = get
    req["budget"].update(request_bytes=100, batch_max_bytes=350)
    plan = api.pipeline(req)
    assert plan["stage"] == "planned" and obj in plan["transport_errors"]
    req["budget"]["size_only"] = False
    result = api.pipeline(req)
    assert result["status"] == "partial"
    assert {r["source"]: r["status"] for r in result["tables"]} == {"rack.a": "ok", obj: "skipped"}
    assert next(r for r in result["tables"] if r["source"] == "rack.a")["rows_total"] is not None


def test_encoded_request_limit_is_checked_independently_of_dispatch(catalog_root):
    req = _body(catalog_root, "separate-request", True)
    req["source"]["resolved"] = descriptor()
    api = Workshop()
    req["budget"].update(request_bytes=4096, batch_max_bytes=20)
    target = api.cells["protocol_target"](req, None, "row_count", identity="rack.a")
    q = api.cells["protocol_question"](req, "row_count", 1, "rack.a", target)
    with pytest.raises(api.cells["OversizeQuestion"], match="configured batch"):
        api.cells["cut_batch"]([q], req["budget"])
    req["budget"].update(request_bytes=4, batch_max_bytes=None)
    with pytest.raises(ValueError, match="request limit"):
        api.cells["protocol_target"](req, None, "row_count", identity="rack.a")
