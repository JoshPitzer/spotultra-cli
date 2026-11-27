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
