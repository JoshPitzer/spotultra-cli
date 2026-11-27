import hashlib
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qsl

import pytest
from exchange_test_support import drive
from kit_test_support import SQL, WS, _add_user, _body, _fabric, _source
from protocol_test_support import Workshop

from spotultra.commands.sources.connection import kit_items
from spotultra.core.kit import pipeline
from spotultra_source_adapters import runtime as adapters


def test_installed_station_adapter_ordinary_discovery(catalog_root, tenant, capsys, tmp_path, monkeypatch):
    notebook = kit_items.notebook_parts()
    release = tmp_path / "installed-release"
    release.mkdir()
    shutil.copy(adapters.__file__, release / "runtime.py")
    monkeypatch.setattr(adapters, "__file__", str(release / "runtime.py"))
    adapters.installed.cache_clear()
    spec = {
        "name": "stations",
        "description": "Station archive",
        "style": "release_adapter",
        "adapter": "station_archive",
        "sink": "binary",
        "options": {"network": "NW"},
        "projection": "Sensor time order is unavailable.",
        "access": "Station archive read operations only.",
    }
    reg = {"source": "stations", "structure": "tabular", "proven": False, "slot": {"transport": "managed_http"}}
    given = {**SQL, "connectionDetails": {"type": "StationArchive", "path": "archive/network"}}
    _fabric(tenant, given)
    _source(tenant, capsys, given, "Stations")
    _add_user(catalog_root, "stations", spec, "StationArchive", reg)
    catalog_module = catalog_root / "profiling" / "user" / "station_archive.py"
    catalog_module.write_text("raise AssertionError('Catalog code executed')")
    check = ["profile-source", "check", "stations"]
    code, _, err = drive(check, tenant, capsys)
    assert code != 0 and "unavailable" in err
    (release / "drivers").mkdir()
    shutil.copy(Path(__file__).parent / "fixtures/release_adapters/station_archive.py", release / "drivers")
    code, _, err = drive(check, tenant, capsys)
    assert code == 0, err
    assert kit_items.notebook_parts() == notebook
    api = Workshop()
    api.lake.protocol_bytes = lambda path, limit: api.lake.answers[path]
    calls = []
    token = "p/? +42"
    broken = False

    def reply(item):
        body = json.loads(item["body"]) if item["method"] == "POST" else dict(parse_qsl(item["query"]))
        assert body["network"] == "NW"
        calls.append((item["path"], body))
        if item["path"] == "archive/read/stations":
            if "resume" in body:
                assert body["resume"] == token
                return b'""\nlow.2\tF32\tread|totals\nother\tF64\tread'
            return f"{token}\nupper/1\tF64\ttotals|read".encode()
        assert item["path"] == "archive/read/sample-totals"
        return b"missing" if broken else {"upper/1": b"00031", "low.2": b"00"}[body["station"]]

    api.get = reply
    tenant.kit = api.pipeline
    assembled = []
    build = pipeline.definition

    def capture(*args):
        value = build(*args)
        assembled.append(json.loads(value))
        return value

    monkeypatch.setattr(pipeline, "definition", capture)
    cmd = ["connection", "discover", given["id"], "--workspace", WS]

    def plan(refresh):
        code, pause, err = drive(cmd + (["--refresh"] if refresh else []), tenant, capsys, authorize=False)
        if code == 0 and "--authorized-by-user" in pause["needs_user"]["then"]:
            code, pause, err = drive(pause["needs_user"]["then"][1:], tenant, capsys, authorize=False)
        assert code == 0, err
        assert "--approved-by-user" in pause["needs_user"]["then"]
        return pause["needs_user"]

    def finish(paused):
        code, output, err = drive(paused["then"][1:], tenant, capsys, authorize=False)
        assert code == 0, err
        return output["status"]

    paused = plan(True)
    assert len(calls) == 2 and "2 row_count" in paused["text"]
    assert finish(paused) == "ok"
    assert [body["station"] for path, body in calls if path.endswith("totals")] == ["upper/1", "low.2"]
    activity = next(a for a in assembled[0]["properties"]["activities"] if a["type"] == "ForEach")
    branch = activity["typeProperties"]["activities"][0]["typeProperties"]
    assert branch["ifFalseActivities"][0]["typeProperties"]["source"]["storeSettings"]["requestMethod"] == "GET"
    source = branch["ifTrueActivities"][0]["typeProperties"]["source"]
    assert source["storeSettings"]["requestMethod"] == "POST" and source["storeSettings"]["requestBody"]["value"] == "@item().body"
    assert source["datasetSettings"]["externalReferences"]["connection"] == given["id"]
    rows = next(v[0] for path, v in api.lake.delta.items() if path.endswith("/tables"))
    assert {r["item"]: r["rows_total"] for r in rows} == {"upper/1": 31, "low.2": 0, "other": None}
    token = "changed & opaque"
    broken = True
    assert finish(plan(True)) == "partial"
    calls.clear()
    assert finish(plan(False)) == "ok" and not calls
    broken = False
    assert finish(plan(True)) == "ok"
    adapters.installed.cache_clear()


def test_sql_server_adapter_uses_connection_and_records_loaded_wheel_member(catalog_root, tenant, capsys, monkeypatch):
    import pyarrow as pa
    import pyarrow.parquet as pq

    spec = {
        "name": "schema_inventory",
        "description": "Visible SQL Server schemas and their table totals.",
        "style": "release_adapter",
        "adapter": "sql_server_schema_catalog",
        "options": {},
        "sink": "parquet",
        "projection": "A schema is a catalog of tables. Each row represents one visible table.",
        "access": "Read visible SQL Server catalog views through the existing connection.",
    }
    reg = {"source": spec["name"], "structure": "tabular", "proven": False, "path": "{SERVER};{DATABASE}", "slot": {"transport": "managed_sql"}}
    _fabric(tenant, SQL)
    _source(tenant, capsys, SQL, "Schemas")
    _add_user(catalog_root, spec["name"], spec, "SQL", reg)
    code, _, err = drive(["profile-source", "check", spec["name"]], tenant, capsys)
    assert code == 0, err
    api = Workshop()
    api.lake.protocol_bytes = lambda path, limit: api.lake.answers[path]
    queries = []
    assembled = []
    build = pipeline.definition

    def capture(*args):
        value = build(*args)
        assembled.append(json.loads(value))
        return value

    def reply(item):
        query = item["query"]
        queries.append(query)
        assert item["file"].endswith(".parquet")
        if "sys.schemas" in query:
            rows = [{"schema_id": 7, "name": "s.o'Brien"}, {"schema_id": 12, "name": "empty"}]
        else:
            assert "sys.tables" in query and ("N's.o''Brien'" in query or "N'empty'" in query)
            rows = [{"table_count": 5 if "Brien" in query else 0}]
        out = pa.BufferOutputStream()
        pq.write_table(pa.Table.from_pylist(rows), out)
        return out.getvalue().to_pybytes()

    monkeypatch.setattr(pipeline, "definition", capture)
    api.get = reply
    tenant.kit = api.pipeline
    cmd = ["connection", "discover", SQL["id"], "--workspace", WS]
    code, result, err = drive([*cmd, "--refresh"], tenant, capsys)
    assert code == 0 and result["status"] == "ok", err
    assert len(queries) == 3
    activity = next(a for a in assembled[0]["properties"]["activities"] if a["type"] == "ForEach")
    source = activity["typeProperties"]["activities"][0]["typeProperties"]["source"]
    assert source["type"] == "SqlServerSource" and source["datasetSettings"]["externalReferences"]["connection"] == SQL["id"]
    assert source["datasetSettings"]["typeProperties"]["database"] == "CRM"
    record = next(json.loads(v) for p, v in api.lake.files.items() if p.endswith("/source.json"))
    observed = record["adapter_runtime"]
    member = "spotultra_source_adapters/drivers/sql_server_schema_catalog.py"
    assert observed["member"] == member and observed["sha256"] == hashlib.sha256((Path(adapters.__file__).parent.parent / member).read_bytes()).hexdigest()
    assert observed["transport"] == "sql_server" and observed["interface"] == 1
    rows = next(v[0] for p, v in api.lake.delta.items() if p.endswith("/tables"))
    assert {r["item"]: r["rows_total"] for r in rows} == {"s.o'Brien": 5, "empty": 0}
    queries.clear()
    assert drive(cmd, tenant, capsys)[0] == 0 and not queries


def test_adapter_release_mismatch_prevents_source_io(catalog_root):
    api = Workshop()
    adapter, digest = adapters.installed("sql_server_schema_catalog")
    req = _body(catalog_root, "release_mismatch", True, refresh=True)
    req["source"]["resolved"] = {
        "adapter": "sql_server_schema_catalog",
        "adapter_digest": "0" * len(digest),
        "style": "release_adapter",
        "options": {},
        "methods": adapter.METHODS,
        "count": {"kind": adapter.COUNT_KIND},
        "release_identity": adapters.identity(adapter, digest),
    }
    with pytest.raises(ValueError, match="digest differs"):
        api.pipeline(req)
    assert not api.calls and not api.lake.delta


def test_post_body_byte_limit_includes_utf8_and_request_target():
    def request(options, kind, identity, cursor):
        return {"path": "r", "query": {"q": "/"}, "body": {"id": identity}}

    reader = SimpleNamespace(TRANSPORT="http", METHODS={"row_count": "POST"}, request=request)
    identity = "café"
    expected = len('r?q=%2F{"id":"café"}'.encode())
    bound = adapters.read_request(reader, {}, "row_count", identity, None, expected)
    assert json.loads(bound["body"]) == {"id": identity}
    with pytest.raises(ValueError, match="byte limit"):
        adapters.read_request(reader, {}, "row_count", identity, None, expected - 1)


@pytest.mark.parametrize("shortage", [0, 1])
def test_approval_admits_the_serialized_post_at_the_exact_batch_boundary(catalog_root, tenant, capsys, tmp_path, monkeypatch, shortage):
    release = tmp_path / "release"
    (release / "drivers").mkdir(parents=True)
    shutil.copy(adapters.__file__, release / "runtime.py")
    shutil.copy(Path(__file__).parent / "fixtures/release_adapters/station_archive.py", release / "drivers")
    monkeypatch.setattr(adapters, "__file__", str(release / "runtime.py"))
    adapters.installed.cache_clear()
    source = {
        "name": "stations",
        "description": "Station counts",
        "style": "release_adapter",
        "adapter": "station_archive",
        "sink": "binary",
        "options": {"network": "NW"},
        "projection": "Ordering unavailable.",
        "access": "Read station metadata.",
    }
    given = {**SQL, "connectionDetails": {"type": "StationArchive", "path": "fixture/stations"}}
    _fabric(tenant, given)
    _source(tenant, capsys, given, "Stations")
    _add_user(
        catalog_root,
        "stations",
        source,
        "StationArchive",
        {"source": "stations", "structure": "tabular", "proven": False, "slot": {"transport": "managed_http"}},
    )
    api = Workshop()
    api.lake.protocol_bytes = lambda path, limit: api.lake.answers[path]
    calls = []
    identity = "café/" * 90

    def read(item):
        calls.append(item)
        return f'""\n{identity}\tF64\ttotals'.encode() if item["method"] == "GET" else b"9"

    api.get = read
    tenant.kit = api.pipeline
    cmd = ["connection", "discover", given["id"], "--workspace", WS, "--refresh"]
    assert drive(cmd, tenant, capsys)[0] == 0
    (post,) = [r for r in calls if r["method"] == "POST"]
    bound = len(json.dumps([post], ensure_ascii=False, separators=(",", ":")).encode()) - shortage
    settings = catalog_root / "_settings/discovery.yaml"
    settings.write_text(settings.read_text().replace("batch_max_bytes: 2000000", f"batch_max_bytes: {bound}"))
    calls.clear()
    code, result, err = drive(cmd, tenant, capsys, authorize=False)
    assert [r["method"] for r in calls] == ["GET"]
    if shortage:
        assert code == 2 and "pipeline batch" in err and not result
        record = next(json.loads(v) for p, v in api.lake.files.items() if p.endswith("/source.json"))
        assert record["status"] == "ok" and record["attempt"]["status"] == "partial"
    else:
        assert code == 0 and "--approved-by-user" in result["needs_user"]["then"], err
        assert drive(result["needs_user"]["then"][1:], tenant, capsys)[0] == 0
        assert calls[-1] == post
    adapters.installed.cache_clear()
