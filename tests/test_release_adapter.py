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


@pytest.mark.parametrize("page_header", [False, True])
def test_installed_station_adapter_ordinary_discovery(catalog_root, tenant, capsys, tmp_path, monkeypatch, page_header):
    notebook = kit_items.notebook_parts()
    release = tmp_path / "installed-release"
    release.mkdir()
    shutil.copytree(Path(adapters.__file__).parent / "bindings", release / "bindings")
    shutil.copy(adapters.__file__, release / "runtime.py")
    monkeypatch.setattr(adapters, "__file__", str(release / "runtime.py"))
    adapters.installed.cache_clear()
    spec = {
        "name": "stations",
        "description": "Station archive",
        "style": "release_adapter",
        "adapter": "station_archive",
        "sink": "binary",
        "options": {"network": "NW", "page_header": page_header},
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
    api.lake.protocol_bytes = lambda path: api.lake.answers[path]
    calls = []
    token = "p/? +42"
    broken = False

    def reply(item):
        body = json.loads(item["body"]) if item["method"] == "POST" else dict(parse_qsl(item["query"]))
        assert body["network"] == "NW"
        calls.append((item["path"], body))
        if item["path"] == "archive/read/stations":
            if item["headers"] or "resume" in body:
                if page_header:
                    assert item["headers"] == f"X-Page-Token: {token}" and "resume" not in body
                else:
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
    assert branch["ifFalseActivities"][0]["typeProperties"]["source"]["storeSettings"]["additionalHeaders"]["value"] == "@item().headers"
    source = branch["ifTrueActivities"][0]["typeProperties"]["source"]
    assert source["storeSettings"]["requestMethod"] == "POST" and source["storeSettings"]["requestBody"]["value"] == "@item().body"
    assert source["storeSettings"]["additionalHeaders"] == {"value": "@item().headers", "type": "Expression"}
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


@pytest.mark.parametrize("connector", ["SQL", "AzureSqlDatabase"])
def test_sql_binding_preserves_version_one_string_calls(connector):
    adapter, _ = adapters.installed("sql_server_schema_catalog")
    transport, _ = adapters.binding(adapter.TRANSPORT)
    path = transport.connection_path(kind=connector)
    assert path == "{SERVER};{DATABASE}"
    entry = {"slot": {"transport": transport.SLOT}, "path": path}
    adapters.registration(adapter, connector, entry, transport.SINK)

    templates = {"datasetSettings": {"externalReferences": {"connection": "caller-template"}}}
    original = json.dumps(templates)
    method = adapter.METHODS["inventory"]
    expected = transport.copy_source(kind=connector, method=method, templates={})
    copied = transport.copy_source(kind=connector, method=method, templates=templates)
    assert copied == expected and "externalReferences" not in copied["datasetSettings"]
    copied["datasetSettings"].clear()
    assert transport.copy_source(connector, method, templates) == expected
    assert json.dumps(templates) == original


def test_sql_binding_validates_before_reading_the_requested_manifest_field(tmp_path, monkeypatch):
    from spotultra import datafiles, profiling_resources

    adapter, _ = adapters.installed("sql_server_schema_catalog")
    transport, _ = adapters.binding(adapter.TRANSPORT)
    monkeypatch.setattr(profiling_resources, "files", lambda package: tmp_path)
    manifest = tmp_path.joinpath(datafiles.PACKAGE_DATA_DIR, *datafiles.PROFILING_FOLDER, "shipped", "manifest.json")
    manifest.parent.mkdir(parents=True)
    bad_kind = "unsupported"
    bad_kind_message = "The managed SQL Server read requires a SQL or AzureSqlDatabase connection"
    registration_message = "Connection registration disagrees with the installed read binding"
    method = adapter.METHODS["inventory"]
    entry = {"slot": {"transport": transport.SLOT}, "path": "{SERVER};{DATABASE}"}

    with pytest.raises(ValueError, match=bad_kind_message):
        transport.connection_path(bad_kind)
    with pytest.raises(ValueError, match=bad_kind_message):
        transport.copy_source(bad_kind, method, {})
    with pytest.raises(ValueError, match=registration_message):
        adapters.registration(adapter, bad_kind, {}, transport.SINK)
    with pytest.raises(ValueError, match=registration_message):
        adapters.registration(adapter, bad_kind, entry, "binary")
    with pytest.raises(ValueError, match=bad_kind_message):
        adapters.registration(adapter, bad_kind, entry, transport.SINK)
    with pytest.raises(FileNotFoundError):
        adapters.registration(adapter, "SQL", entry, transport.SINK)

    manifest.write_text(json.dumps({"connectors": {"SQL": {"path": entry["path"]}}}))
    adapters.registration(adapter, "SQL", entry, transport.SINK)
    with pytest.raises(ValueError, match=registration_message):
        adapters.registration(adapter, "SQL", {**entry, "path": "mismatch"}, transport.SINK)
    with pytest.raises(KeyError, match="slot"):
        transport.copy_source("SQL", method, {})

    manifest.write_text(json.dumps({"connectors": {"SQL": {"slot": {"datasetSettings": {"externalReferences": {}}}}}}))
    assert transport.copy_source("SQL", method, {}) == {"datasetSettings": {}}
    with pytest.raises(KeyError, match="path"):
        transport.connection_path("SQL")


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
    api.lake.protocol_bytes = lambda path: api.lake.answers[path]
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


@pytest.mark.parametrize("mismatch", ["driver", "binding"])
def test_adapter_release_mismatch_prevents_source_io(catalog_root, mismatch):
    api = Workshop()
    adapter, digest = adapters.installed("sql_server_schema_catalog")
    observed = adapters.identity(adapter, digest)
    if mismatch == "binding":
        observed["binding_sha256"] = "0" * 64
    req = _body(catalog_root, "release_mismatch", True, refresh=True)
    req["source"]["resolved"] = {
        "adapter": "sql_server_schema_catalog",
        "adapter_digest": "0" * len(digest) if mismatch == "driver" else digest,
        "style": "release_adapter",
        "options": {},
        "methods": adapter.METHODS,
        "count": {"kind": adapter.COUNT_KIND},
        "release_identity": observed,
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


@pytest.mark.parametrize("shortage", [0, 1, 64])
def test_approval_admits_the_serialized_post_at_the_exact_batch_boundary(catalog_root, tenant, capsys, tmp_path, monkeypatch, shortage):
    release = tmp_path / "release"
    (release / "drivers").mkdir(parents=True)
    shutil.copytree(Path(adapters.__file__).parent / "bindings", release / "bindings")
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
    api.lake.protocol_bytes = lambda path: api.lake.answers[path]
    calls = []
    adapter, _ = adapters.installed("station_archive")
    sample = dict(adapters.read_request(adapter, {"network": "NW"}, "row_count", "x", None, 8192), name="row_count_1", file="row_count_1.txt")
    overhead = len(json.dumps([sample], separators=(",", ":")).encode()) - 1
    identity = "a" * (249 - overhead)

    def read(item):
        calls.append(item)
        return f'""\n{identity}\tF64\ttotals'.encode() if item["method"] == "GET" else b"9"

    api.get = read
    tenant.kit = api.pipeline
    cmd = ["connection", "discover", given["id"], "--workspace", WS, "--refresh"]
    assert drive(cmd, tenant, capsys)[0] == 0
    (post,) = [r for r in calls if r["method"] == "POST"]
    assert len(json.dumps([post], ensure_ascii=False, separators=(",", ":")).encode()) == 249
    bound = 249 - shortage
    settings = catalog_root / "_settings/discovery.yaml"
    settings.write_text(settings.read_text().replace("batch_max_bytes: null", f"batch_max_bytes: {bound}"))
    calls.clear()
    code, result, err = drive(cmd, tenant, capsys, authorize=False)
    assert [r["method"] for r in calls] == ["GET"]
    if shortage:
        assert code == 2 and "configured batch" in err and not result
        record = next(json.loads(v) for p, v in api.lake.files.items() if p.endswith("/source.json"))
        assert record["status"] == "ok" and record["attempt"]["status"] == "partial"
    else:
        assert code == 0 and "--approved-by-user" in result["needs_user"]["then"], err
        assert drive(result["needs_user"]["then"][1:], tenant, capsys)[0] == 0
        assert calls[-1] == post
    adapters.installed.cache_clear()


def test_installing_a_new_managed_copy_binding_and_driver_preserves_common_notebook(catalog_root, tenant, capsys, tmp_path, monkeypatch):
    notebook = kit_items.notebook_parts()
    release = tmp_path / "installed"
    release.mkdir()
    shutil.copy(adapters.__file__, release / "runtime.py")
    for folder in ("bindings", "drivers"):
        (release / folder).mkdir()
    monkeypatch.setattr(adapters, "__file__", str(release / "runtime.py"))
    adapters.installed.cache_clear()
    fixtures = Path(__file__).parent / "fixtures"
    shutil.copy(fixtures / "release_adapters/archive_files.py", release / "drivers")
    spec = {
        "name": "archive_files",
        "description": "Archive listings",
        "style": "release_adapter",
        "adapter": "archive_files",
        "sink": "binary",
        "options": {},
        "projection": "Published inventory and totals only.",
        "access": "Read metadata files through the SFTP connection.",
    }
    reg = {"source": "archive_files", "structure": "tabular", "proven": False, "slot": {"transport": "managed_sftp_file"}}
    given = {**SQL, "connectionDetails": {"type": "Sftp", "path": "fixture/archive"}}
    _fabric(tenant, given)
    _source(tenant, capsys, given, "Archive")
    _add_user(catalog_root, "archive_files", spec, "Sftp", reg)
    check = ["profile-source", "check", "archive_files"]
    assert drive(check, tenant, capsys)[0] != 0
    binding_file = release / "bindings/sftp_files.py"
    shutil.copy(fixtures / "release_bindings/sftp_files.py", binding_file)
    assert drive(check, tenant, capsys)[0] == 0
    assert kit_items.notebook_parts() == notebook
    native = {
        "inventory/root.bin": b"more\0east",
        "inventory/more.bin": b"\0west|_info",
        "counts/east.bin": bytes.fromhex("00000021"),
        "counts/west.bin": bytes(4),
    }
    calls, compiled = [], []
    api = Workshop()
    api.lake.protocol_bytes = lambda path: api.lake.answers[path]

    def read(item):
        path = item["folder"] + "/" + item["leaf"]
        calls.append(path)
        return native[path]

    build = pipeline.definition

    def capture(*args):
        result = build(*args)
        compiled.append(json.loads(result))
        return result

    monkeypatch.setattr(pipeline, "definition", capture)
    api.get = read
    tenant.kit = api.pipeline
    cmd = ["connection", "discover", given["id"], "--workspace", WS]
    fresh = [*cmd, "--refresh"]
    code, pause, err = drive(fresh, tenant, capsys, authorize=False)
    if code == 0 and "--authorized-by-user" in pause["needs_user"]["then"]:
        code, pause, err = drive(pause["needs_user"]["then"][1:], tenant, capsys, authorize=False)
    assert code == 0 and "--approved-by-user" in pause["needs_user"]["then"] and calls == ["inventory/root.bin", "inventory/more.bin"], err
    assert drive(pause["needs_user"]["then"][1:], tenant, capsys)[0] == 0
    assert calls[2:] == ["counts/east.bin", "counts/west.bin"]
    activity = next(a for a in compiled[0]["properties"]["activities"] if a["type"] == "ForEach")
    source = activity["typeProperties"]["activities"][0]["typeProperties"]["source"]
    assert source["storeSettings"]["type"] == "SftpReadSettings"
    dataset = source["datasetSettings"]
    assert dataset["externalReferences"] == {"connection": given["id"]}
    assert dataset["typeProperties"]["location"]["fileName"]["value"] == "@item().leaf"

    def record():
        return next(json.loads(v) for p, v in api.lake.files.items() if p.endswith("/source.json"))

    complete = record()
    assert complete["adapter_runtime"]["binding_sha256"] == hashlib.sha256(binding_file.read_bytes()).hexdigest()
    rows = next(versions[complete["contents"]["tables"]] for path, versions in api.lake.delta.items() if path.endswith("/tables"))
    assert {r["item"]: r["rows_total"] for r in rows} == {"east": 33, "west": 0, "_info": None}
    native["counts/west.bin"] = b""
    code, result, err = drive(fresh, tenant, capsys)
    assert code == 0 and result["status"] == "partial" and record()["contents"] == complete["contents"], err
    calls.clear()
    assert drive(cmd, tenant, capsys)[0] == 0 and not calls
    native["counts/west.bin"] = bytes(4)
    assert drive(fresh, tenant, capsys)[0] == 0 and record()["status"] == "ok" and "attempt" not in record()
    adapters.installed.cache_clear()


@pytest.mark.parametrize(("name", "value", "cursor"), [("Authorization", "abc", "abc"), ("X-Page-Token", "a\r\nb", "a\r\nb"), ("X-Page-Token", "other", "abc")])
def test_http_continuation_field_is_bound_to_the_returned_token(name, value, cursor):
    transport, _ = adapters.binding("http")
    with pytest.raises(ValueError, match="continuation header"):
        transport.encode("GET", {"path": "inventory", "headers": {name: value}}, cursor)


def test_paged_post_counts_variable_header_separator_in_the_copy_request():
    token = "c" * 21
    target = {"path": "read", "headers": {"X-Page-Token": token}, "body": {"query": "records"}}
    reader = SimpleNamespace(TRANSPORT="http", METHODS={"inventory": "POST"}, request=lambda *args: target)
    fields = adapters.read_request(reader, {}, "inventory", None, token, 60)
    with pytest.raises(ValueError, match="byte limit"):
        adapters.read_request(reader, {}, "inventory", None, token, 59)
    assert fields["headers"] == f"Content-Type: application/json\r\nX-Page-Token: {token}"
    assert len((fields["path"] + fields["headers"].removeprefix("Content-Type: application/json") + fields["body"]).encode()) == 60


@pytest.mark.parametrize("invalid", [["GET"], {"method": "GET"}, "DELETE"])
def test_profile_source_check_reports_invalid_installed_phase(catalog_root, tenant, capsys, tmp_path, monkeypatch, invalid):
    release = tmp_path / "release"
    (release / "drivers").mkdir(parents=True)
    shutil.copytree(Path(adapters.__file__).parent / "bindings", release / "bindings")
    monkeypatch.setattr(adapters, "__file__", str(release / "runtime.py"))
    adapters.installed.cache_clear()
    fixture = Path(__file__).parent / "fixtures/release_adapters/station_archive.py"
    (release / "drivers/invalid_phase.py").write_text(fixture.read_text() + f"\nMETHODS['inventory'] = {invalid!r}\n")
    spec = {
        "name": "stations",
        "description": "Station counts",
        "style": "release_adapter",
        "adapter": "invalid_phase",
        "sink": "binary",
        "options": {"network": "NW"},
        "projection": "Ordering unavailable.",
        "access": "Read station metadata.",
    }
    _add_user(
        catalog_root, "stations", spec, "StationArchive", {"source": "stations", "structure": "tabular", "proven": False, "slot": {"transport": "managed_http"}}
    )
    code, _, err = drive(["profile-source", "check", "stations"], tenant, capsys)
    assert code == 2 and all(word in err for word in ("invalid_phase", "METHODS", "inventory", "GET", "POST"))


def test_sql_schema_inventory_above_old_page_size_with_optional_paging():
    import pyarrow as pa
    import pyarrow.parquet as pq

    adapter, _ = adapters.installed("sql_server_schema_catalog")
    rows = [{"schema_id": n, "name": f"schema{n}"} for n in range(1, 84)]
    output = pa.BufferOutputStream()
    pq.write_table(pa.Table.from_pylist(rows), output)
    raw = output.getvalue().to_pybytes()
    assert "TOP" not in adapter.request({}, "inventory", None, None)["query"]
    objects, cursor = adapter.inventory({}, raw)
    assert len(objects) == 83 and cursor is None
    assert adapter.inventory({"page_size": 83}, raw)[1] == "83"
    query = adapter.request({"page_size": 83}, "inventory", None, "83")["query"]
    assert "TOP (83)" in query and "schema_id > 83" in query


def test_reviewed_driver_name_above_64_characters(tmp_path, monkeypatch):
    root = tmp_path / "release"
    (root / "drivers").mkdir(parents=True)
    shutil.copytree(Path(adapters.__file__).parent / "bindings", root / "bindings")
    name = "reviewed_" + "station_" * 10
    shutil.copy(Path(__file__).parent / "fixtures/release_adapters/station_archive.py", root / "drivers" / (name + ".py"))
    monkeypatch.setattr(adapters, "__file__", str(root / "runtime.py"))
    adapter, _ = adapters.installed(name)
    assert adapter.TRANSPORT == "http"


def test_multiple_reviewed_continuation_headers_share_the_wire_budget():
    transport, _ = adapters.binding("http")
    headers = {"X-Page-Token": "abc", "X-Next-Cursor": "abc"}
    fields, wire = transport.encode("GET", {"path": "page", "headers": headers}, "abc")
    assert fields["headers"] == "X-Page-Token: abc\r\nX-Next-Cursor: abc"
    assert wire == ("page" + fields["headers"]).encode()
