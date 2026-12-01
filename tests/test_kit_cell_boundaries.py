import ast
import base64
import json
import symtable
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from kit_test_support import _request, _source_cells

from spotultra.commands.sources.connection import kit_items
from spotultra.core.kit import names as kit_names


def _notebook():
    return json.loads(base64.b64decode(kit_items.notebook_parts()[0]["payload"]))


def _references(table):
    found = {s.get_name() for s in table.get_symbols() if s.is_global() and s.is_referenced()}
    for child in table.get_children():
        found.update(_references(child))
    return found


def test_saved_diagnostic_keeps_full_multiline_exception(monkeypatch):
    cells = _source_cells()
    message = "source problem: 界\n" * 300 + "invalid column: OrderDate"
    formatted = cells["error_text"](ValueError(message))
    expected = f"ValueError: {message}"
    assert formatted == expected
    document = json.dumps({"error": formatted}, ensure_ascii=False).encode()
    store = cells["SparkStore"]()
    store.root = "lake"
    store.fs = SimpleNamespace(
        exists=lambda path: True,
        ls=lambda folder: [SimpleNamespace(name="result.json", isDir=False, size=len(document))],
        head=lambda path, size: document[:size].decode(),
    )
    monkeypatch.setitem(cells["spark_rules"](), "head_bytes", 100)
    assert cells["read_json"](store, "result.json") == {"error": expected}


def test_notebook_global_owners_precede_their_consumers():
    owners, references = {}, []
    for index, cell in enumerate(_notebook()["cells"]):
        if cell["cell_type"] != "code":
            continue
        source = "".join(cell["source"])
        table = symtable.symtable(source, str(index), "exec")
        references.append((index, _references(table)))
        for symbol in table.get_symbols():
            if symbol.is_assigned() or symbol.is_imported():
                name = symbol.get_name()
                assert name not in owners, (name, index, owners.get(name))
                owners[name] = index
    for index, names in references:
        assert not [name for name in names if owners.get(name, index) > index]
    assert {"build_model", "questions_for", "parse_request", "consistent_frequencies", "SparkEngine"} <= owners.keys()
    assert len({owners["SqlQuestions"], owners["ODataQuestions"], owners["questions_for"]}) == 3


def test_request_progress_measurements_and_read_limits_have_separate_owners():
    cells = _notebook()["cells"][1:]
    entries = kit_names.notebook()["cells"]
    domains = {"source_work.py": "status_doc", "measurement.py": "consistent_frequencies", "read_budget.py": "row_limit"}
    policy_names = set(domains.values())
    inspected = set()
    for entry, cell in zip(entries, cells, strict=True):
        filename = entry.get("file")
        if filename not in domains:
            continue
        symbols = symtable.symtable("".join(cell["source"]), filename, "exec")
        defined = {s.get_name() for s in symbols.get_symbols() if s.is_assigned()}
        assert defined & policy_names == {domains[filename]}
        assert not (_references(symbols) & (policy_names - {domains[filename]}))
        inspected.add(filename)
    assert inspected == domains.keys()


def test_spark_adapters_load_before_the_only_host_exit_and_preserve_plan_bytes(monkeypatch):
    request = _request("plan", refresh=True)
    request["lakehouse"]["workspace_id"] = "ws"
    request_text = json.dumps(request)
    calls = []
    fs = SimpleNamespace(
        head=lambda path, limit: request_text,
        ls=lambda path: [],
        put=lambda path, text, overwrite: calls.append((path, text, overwrite)),
    )
    exits = []
    host = SimpleNamespace(fs=fs, notebook=SimpleNamespace(exit=exits.append))
    monkeypatch.setitem(sys.modules, "notebookutils", host)
    scope = {"request_file": "request.json", "spark": SimpleNamespace(conf={})}
    codes = [cell for cell in _notebook()["cells"] if cell["cell_type"] == "code"]
    for cell in codes[:-1]:
        exec("".join(cell["source"]), scope)
    assert "SparkEngine" in scope and "kit_nbu" not in scope and exits == []
    last = "".join(codes[-1]["source"])
    assert codes[-1]["metadata"]["tags"] == ["kit-adapter"]
    assert sum(isinstance(n, ast.Attribute) and n.attr == "exit" for n in ast.walk(ast.parse(last))) == 1
    exec(last, scope)
    run = request["run_id"]
    head = {"run_id": run, "status": "ok", "route": scope["settings"]()["route"], "size_only": True}
    assert exits == [json.dumps(head)]
    result = dict(head, tables=[], columns=[], keys=[], values=[], skipped=[])
    expected = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    engine = scope["SparkEngine"](scope["spark"], "ws", "lh", fs)
    assert calls == [(engine.resolve(scope["run_file"](run, "result")), expected, True)]
    engine.spark = Mock()
    engine.spark.sql.return_value.collect.return_value = [SimpleNamespace(asDict=lambda: {"n": 5})]
    assert engine.query("SELECT 5 AS n") == [{"n": 5}]
    engine.spark.sql.assert_called_once_with("SELECT 5 AS n")
    frame = Mock()
    engine.cached.append(frame)
    engine.close()
    frame.unpersist.assert_called_once_with()


def test_spark_file_inventory_walks_nested_tables_and_keeps_partition_roots(tmp_path):
    cells = _source_cells()
    root = tmp_path / "Files"
    files = [
        "summary.csv",
        "sales/archive/orders/_delta_log/commit.json",
        "sales/archive/orders/year=2025/part.parquet",
        "finance/orders/_delta_log/commit.json",
        "sales_archive_orders/part.csv",
        "warehouse/facts/year=2024/month=12/a.parquet",
        "warehouse/facts/year=2025/month=01/b.parquet",
        "mixed/data.csv",
        "mixed/nested/stock/part.parquet",
        "_staging/ignored.csv",
        "sales/.cache/ignored.csv",
        "empty/notes.md",
    ]
    for name in files:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"data")

    visited = []

    def listing(path):
        folder = root / path.removeprefix("test://Files").strip("/")
        visited.append(folder.relative_to(root).as_posix())
        return [
            SimpleNamespace(
                name=p.name + ("/" if p.is_dir() else ""), path="test://Files/" + p.relative_to(root).as_posix(), isDir=p.is_dir(), size=p.stat().st_size
            )
            for p in sorted(folder.iterdir())
        ]

    engine = cells["SparkEngine"](Mock(), "ws", "lh", SimpleNamespace(ls=listing))
    req = _request("plan")
    req["sources"][0]["path"] = "test://Files"
    req["file_profiles"] = {"finance/orders": {"mode": "preview", "max_rows": 7}}
    cells["expand_sources"](engine, req)
    cells["check_file_sources"](req)
    sources = {s["item"]: s for s in req["sources"]}
    expected = {
        "summary.csv": "csv",
        "sales/archive/orders": "delta",
        "finance/orders": "delta",
        "sales_archive_orders": "csv",
        "warehouse/facts": "parquet",
        "mixed": "csv",
        "mixed/nested/stock": "parquet",
    }
    assert {s["item"]: (s["path"], s["format"]) for s in req["sources"]} == {name: ("test://Files/" + name, fmt) for name, fmt in expected.items()}
    assert len(req["sources"]) == len(expected) == len({s["name"] for s in req["sources"]})
    assert sources["finance/orders"]["max_rows"] == 7
    assert not any(path.startswith(("sales/archive/orders/", "finance/orders/", "_staging", "sales/.cache")) for path in visited)
    assert engine.datasets("test://Files/sales/archive/orders", req["datasets"]) == [("orders", "test://Files/sales/archive/orders", "delta")]
    assert engine.datasets("test://Files/warehouse/facts", req["datasets"]) == [("facts", "test://Files/warehouse/facts", "parquet")]

    mixed = sources["mixed"]
    assert engine.size(mixed)["bytes"] == 4
    engine.reader = Mock()
    frame = engine.reader.return_value.option.return_value.load.return_value
    frame.persist.return_value = frame
    engine.register(mixed, {}, {"strategy": "full"})
    engine.reader.return_value.option.assert_called_with("basePath", "test://Files/mixed")
    engine.reader.return_value.option.return_value.load.assert_called_once_with(["test://Files/mixed/data.csv"])

    req["joins"] = [{"from": "finance/orders", "to": "sales/archive/orders", "from_columns": ["id"]}]
    cells["joined_sources"](req)
    assert {s["item"] for s in req["sources"]} == {"finance/orders", "sales/archive/orders"}
    [join] = cells["planned_joins"](req)
    assert (join["from"], join["to"]) == (sources["finance/orders"]["name"], sources["sales/archive/orders"]["name"])


@pytest.mark.parametrize("partitioned", [False, True])
def test_mixed_folder_plans_and_reads_each_format_separately(partitioned):
    cells = _source_cells()
    root = "test://Files"
    folder = root + "/orders"
    data = folder + "/year=2025" if partitioned else folder
    parquet = [f"{data}/part-{i}.parquet" for i in range(10)]
    rejected = data + "/rejected-orders.csv"

    def entry(path, size=None):
        return SimpleNamespace(name=path.rsplit("/", 1)[1], path=path, isDir=size is None, size=size)

    tree = {root: [entry(folder)], data: [*(entry(path, 8) for path in parquet), entry(rejected, 3), entry(data + "/_ignored.csv", 19)]}
    if partitioned:
        tree[folder] = [entry(data)]
    engine = cells["SparkEngine"](Mock(), "ws", "lh", SimpleNamespace(ls=tree.__getitem__))
    request = _request("plan")
    request["sources"][0]["path"] = root
    request["budget"].update(sample_rows=10, full_scan_max_bytes=100, max_scan_bytes_per_source=100, max_scan_bytes_total=100)
    request["file_profiles"] = {"orders": {"mode": "full"}, "orders [csv]": {"mode": "preview", "max_rows": 2}}
    planned, _ = cells["profile_sources"](engine, json.loads(json.dumps(request)))
    assert {t["item"]: (t["status"], t["size_files"], t["size_bytes"], t["est_scan_bytes"]) for t in planned} == {
        "orders [parquet]": ("planned", 10, 80, 80),
        "orders [csv]": ("planned", 1, 3, 3),
    }
    assert len(planned) == 2
    request["approved_reads"] = {t["source"]: t["read_scope"] for t in planned}
    cells["expand_sources"](engine, request)
    cells["check_file_sources"](request)
    sources = {s["format"]: s for s in request["sources"]}
    assert sources["csv"]["max_rows"] == 2 and sources["parquet"]["mode"] == "full"
    for fmt, files in (("csv", [rejected]), ("parquet", parquet)):
        source = sources[fmt]
        engine.reader = Mock()
        loader = engine.reader.return_value.option.return_value.load
        plan = request["approved_reads"][source["name"]]
        engine.register(source, {}, plan)
        engine.reader.assert_called_once_with(fmt, {})
        loader.assert_called_once_with(files)
        engine.reader.return_value.option.assert_called_once_with("basePath", folder)


def test_run_file_and_value_primitives_keep_their_wire_formats():
    cells = _source_cells()
    supplied = {"source": {"name": "fixture"}, "run_id": "known-run"}
    assert cells["parse_request"](json.dumps(supplied)) == dict(supplied, joins=[])
    generated = cells["parse_request"]({"source": {"name": "fixture"}})["run_id"]
    assert len(generated) == cells["settings"]()["run_id"]["random_hex_chars"]
    assert cells["run_id_for"]({"run_id": generated}) == generated
    with pytest.raises(ValueError):
        cells["parse_request"]({"run_id": "known-run"})
    with pytest.raises(ValueError):
        cells["parse_request"](dict(supplied, run_id="../escape"))
    assert cells["quote"]("a'b", {"escape": [["'", "''"]], "template": "'{text}'"}) == "'a''b'"


def test_spark_store_writes_schema_order_and_reads_the_recorded_version(monkeypatch):
    cells = _source_cells()
    spark = Mock()
    fs = Mock()
    engine = cells["SparkEngine"](spark, "ws", "lh", fs)
    types = SimpleNamespace(StructType=tuple, StructField=lambda *args: args, StringType=lambda: "string", LongType=lambda: "long")

    def col(name):
        return SimpleNamespace(asc=lambda: (name, "asc"), desc=lambda: (name, "desc"))

    monkeypatch.setitem(sys.modules, "pyspark.sql", SimpleNamespace(types=types, functions=SimpleNamespace(col=col)))
    delta = Mock()
    delta.forPath.return_value.history.return_value.collect.return_value = [{"version": 7}]
    monkeypatch.setitem(sys.modules, "delta.tables", SimpleNamespace(DeltaTable=delta))
    writer = Mock()
    writer.format.return_value = writer.mode.return_value = writer.option.return_value = writer
    spark.createDataFrame.return_value.coalesce.return_value.write = writer
    rows = [{"n": 3, "key": "a"}]
    target = engine.resolve("Files/test")
    assert engine.write_rows("Files/test", [("key", "string"), ("n", "long")], rows) == 7
    spark.createDataFrame.assert_called_once_with([("a", 3)], (("key", "string", True), ("n", "long", True)))
    writer.format.assert_called_once_with("delta")
    writer.save.assert_called_once_with(target)
    delta.forPath.assert_called_once_with(spark, target)
    reader = spark.read.format.return_value
    frame = reader.option.return_value.load.return_value
    frame.orderBy.return_value.collect.return_value = [SimpleNamespace(asDict=lambda: rows[0])]
    assert engine.read_rows("Files/test", 7, [("key", True), ("n", False)]) == rows
    reader.option.assert_called_once_with("versionAsOf", 7)
    reader.option.return_value.load.assert_called_once_with(target)
    frame.orderBy.assert_called_once_with(("key", "asc"), ("n", "desc"))


def test_file_preview_plans_use_the_row_setting_and_account_for_the_upstream_read():
    cells = _source_cells()
    budget = {
        "full_scan_max_bytes": 60,
        "sample_target_bytes": 30,
        "sample_rows": 7,
        "max_scan_bytes_per_source": 100,
        "max_scan_bytes_total": 120,
    }

    def plan(size, files=1, spent=0, **source):
        return cells["plan_source"](source, {"bytes": size, "files": files}, budget, spent, None)

    assert (plan(50)["strategy"], plan(50)["max_rows"]) == ("full", None)
    assert (plan(90)["strategy"], plan(90)["max_rows"], plan(90)["est_scan_bytes"]) == ("capped", 7, 90)
    assert (plan(90, 3)["strategy"], plan(90, 3)["max_rows"]) == ("file_sample", 7)
    assert plan(90, max_rows=3)["max_rows"] == 3
    assert plan(90, max_rows=6_000_000)["max_rows"] == 6_000_000
    assert "dataset's max_rows" in plan(90, max_rows=6_000_000)["note"]
    assert "catalog sample_rows" in plan(90)["note"]
    assert plan(90, mode="full")["max_rows"] is None
    assert plan(50, mode="preview")["strategy"] == "capped"
    assert plan(50, max_rows=12)["max_rows"] == 12
    budget["sample_rows"] = 6_000_000
    assert plan(90)["max_rows"] == 6_000_000
    fallback = plan(180, files=6, mode="full")
    assert fallback["strategy"] == "file_sample" and "Full profile estimate: 180 B; available scan budget: 100 B" in fallback["note"]
    assert plan(180, mode="full")["strategy"] == "skip"
    with pytest.raises(ValueError, match="uses all rows"):
        plan(50, mode="full", max_rows=10)
    with pytest.raises(ValueError, match="positive integer"):
        plan(50, max_rows=0)
    assert plan(90, spent=50)["strategy"] == "skip"
    assert plan(500_000_000_000)["strategy"] == "skip"
    assert plan(None)["strategy"] == "skip"
    assert "entire dataset" in plan(None)["note"] and "measurements are skipped" in plan(None)["note"]


def test_file_preferences_reach_the_plan_and_the_approved_measurement(monkeypatch):
    from spotultra.core.kit import result as kit_result

    cells = _source_cells()
    engine = Mock()
    engine.memory_bytes.return_value = None
    engine.datasets.return_value = [("Sales", "sales", "parquet"), ("Forecast", "forecast", "parquet")]
    sizes = {"Sales": 120, "Forecast": 80}
    engine.size.side_effect = lambda s: {"bytes": sizes[s["item"]], "files": 4}
    req = {
        "sources": [{"name": "connection", "path": "root", "expand": True}],
        "datasets": {},
        "options": {},
        "budget": {
            "size_only": True,
            "joins_only": False,
            "full_scan_max_bytes": 50,
            "max_scan_bytes_per_source": 100,
            "max_scan_bytes_total": 150,
            "sample_target_bytes": 30,
            "sample_rows": 17,
        },
        "file_profiles": {"Sales": {"mode": "full"}, "Forecast": {"max_rows": 6_000_000}},
    }
    planned, _ = cells["profile_sources"](engine, json.loads(json.dumps(req)))
    engine.memory_bytes.assert_not_called()
    lines, _ = kit_result.plan({"tables": planned})
    assert "Full profile estimate: 120 B; available scan budget: 100 B" in lines[0] and "catalog sample_rows" in lines[0]
    assert "6000000 rows from this dataset's max_rows" in lines[1]
    assert "planned" in lines[0] and all(row["strategy"] == "file_sample" for row in planned)
    req["budget"]["size_only"] = False
    req["approved_reads"] = {row["source"]: row["read_scope"] for row in planned}
    observed = []
    monkeypatch.setitem(cells, "profile_file_source", lambda _engine, s, _t, plan, _opts, _found: observed.append((s["item"], plan["max_rows"])))
    measured, _ = cells["profile_sources"](engine, json.loads(json.dumps(req)))
    assert all(t["status"] == "ok" for t in measured)
    assert observed == [("Sales", 17), ("Forecast", 6_000_000)]
    observed.clear()
    req["file_profiles"]["Forecast"]["max_rows"] = 12
    measured, _ = cells["profile_sources"](engine, json.loads(json.dumps(req)))
    assert observed == [("Sales", 17)] and measured[1]["status"] == "failed" and "since approval" in measured[1]["error"]


def test_full_file_statistics_do_not_install_a_spark_row_limit():
    cells = _source_cells()
    engine = cells["SparkEngine"](Mock(), "ws", "lh", Mock())
    reader = Mock()
    engine.reader = Mock(return_value=reader)
    frame = reader.load.return_value
    frame.persist.return_value = frame
    engine.query = Mock(return_value=[{"n": 8_000_000}])
    engine.columns = Mock(return_value=[])
    budget = {"sample_rows": 6_000_000, "full_scan_max_bytes": 150, "max_scan_bytes_per_source": 150, "max_scan_bytes_total": 150}
    source = {"name": "Sales", "path": "Files/Sales", "format": "parquet", "mode": "full"}
    plan = cells["plan_source"](source, {"bytes": 120, "files": 1}, budget, 0, None)
    table = cells["new_file_table"](source | {"item": "Sales"})
    found = {"views": {}, "keys_full": {}, "coltypes": {}}
    full, rows = cells["register_file_source"](engine, source, table, plan, {}, found)
    frame.limit.assert_not_called()
    frame.count.assert_not_called()
    assert rows == table["rows_total"] == table["rows_profiled"] == 8_000_000 and full["capped_at"] is None
    source["mode"] = "preview"
    preview = engine.register(source, {}, cells["plan_source"](source, {"bytes": 120, "files": 1}, budget, 0, None))
    frame.limit.assert_called_once_with(6_000_000)
    assert preview["capped_at"] == 6_000_000


def test_memory_scan_cap_is_opt_in_and_explains_a_changed_read():
    from spotultra.core.kit import result as kit_result

    cells = _source_cells()
    gib = 1024**3
    budget = {
        "full_scan_max_bytes": 2 * gib,
        "sample_target_bytes": gib,
        "sample_rows": 325,
        "memory_share": 0.5,
        "max_scan_bytes_per_source": 20 * gib,
        "max_scan_bytes_total": 40 * gib,
    }
    source = {"name": "Sales", "mode": "full"}

    def plan(files=12, memory=16 * gib, spent=0):
        return cells["plan_source"](source, {"bytes": 12 * gib, "files": files}, budget, spent, memory)

    assert plan()["strategy"] == "full"
    budget["limit_scan_by_memory"] = False
    assert plan()["strategy"] == "full" and plan()["max_rows"] is None and "memory" not in plan()["note"]
    budget["limit_scan_by_memory"] = True
    alternative = plan()
    assert alternative["strategy"] == "file_sample" and alternative["max_rows"] == 325
    lines, _ = kit_result.plan(
        {
            "tables": [
                {
                    "item": "Sales",
                    "format": "parquet",
                    "status": "planned",
                    "size_bytes": 12 * gib,
                    "est_scan_bytes": alternative["est_scan_bytes"],
                    "strategy": alternative["strategy"],
                    "plan_note": alternative["note"],
                }
            ]
        }
    )
    text = lines[0]
    for expected in (
        "12.0 GiB",
        "full profile",
        "per-source budget of 20.0 GiB",
        "remaining run budget of 40.0 GiB",
        "8.0 GiB (50% of estimated pool memory of 16.0 GiB)",
        "Proposed alternative",
        "325",
    ):
        assert expected in text
    skipped = plan(files=1)
    assert skipped["strategy"] == "skip" and "Skip this row scan" in skipped["note"]
    lines, total = kit_result.plan(
        {
            "tables": [
                {
                    "item": "Sales",
                    "format": "parquet",
                    "status": "skipped",
                    "size_bytes": 12 * gib,
                    "est_scan_bytes": skipped["est_scan_bytes"],
                    "strategy": "skip",
                    "plan_note": skipped["note"],
                }
            ]
        }
    )
    assert total == 0 and "No data scan is planned" in lines[0]
    assert plan(memory=24 * gib)["strategy"] == "full"
    assert plan(memory=None)["strategy"] == "full" and "estimate is unavailable" in plan(memory=None)["note"]
    budget["limit_scan_by_memory"] = False
    assert plan(files=1, spent=31 * gib)["strategy"] == "skip"
    budget["max_scan_bytes_per_source"] = 10 * gib
    assert plan(files=1)["strategy"] == "skip"


@pytest.mark.parametrize("share", [0, -0.1, 1.1, True, "0.5", float("nan")])
def test_enabled_memory_cap_requires_a_valid_fraction(share):
    cells = _source_cells()
    budget = {"max_scan_bytes_per_source": 100, "max_scan_bytes_total": 100, "full_scan_max_bytes": 100, "limit_scan_by_memory": True, "memory_share": share}
    with pytest.raises(ValueError, match="memory_share"):
        cells["plan_source"]({}, {"bytes": 10, "files": 1}, budget, 0, 50)
