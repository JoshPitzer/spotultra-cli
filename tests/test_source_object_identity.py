import json
import sqlite3
from contextlib import closing
from pathlib import Path

from exchange_test_support import drive
from kit_test_support import WS, SourceLake, _add, _add_user, _fabric, _source_cells, drive_pipeline

from spotultra.commands.requirements import datasource
from spotultra.core import connection
from spotultra.core.project import DISCOVERY_DIR, WORK_DIR


def test_keys_preserve_component_boundaries_and_escape_literals():
    key = _source_cells()["object_key"]
    assert key("ordinary", "table") == "ordinary.table"
    assert key("", "bare") == "bare"
    pairs = [
        ("north.zone", "meter"),
        ("north", "zone.meter"),
        ("", "north.zone.meter"),
        ("north", r"zone\.meter"),
        (r"north\.zone", "meter"),
        ("north.", "meter"),
        ("north", ".meter"),
    ]
    assert len({key(*pair) for pair in pairs}) == len(pairs)


def test_identically_spelled_qualified_names_remain_independent_through_discover_and_reuse(catalog_root, tenant, capsys):
    source = json.loads((Path(__file__).parent / "fixtures/source_identity/sqlite_identity.json").read_text())
    connector = "IdentityFixture"
    entry = {
        "source": source["name"],
        "structure": "tabular",
        "slot": {
            "type": "OdbcSource",
            "query": {"value": "@item().query", "type": "Expression"},
            "datasetSettings": {"type": "OdbcTable", "externalReferences": {"connection": "{{CONNECTION_ID}}"}},
        },
        "proven": False,
    }
    _add_user(catalog_root, source["name"], source, connector, entry)
    cid = "11111111-8f12-4012-8b46-123456789abc"
    held = {"id": cid, "displayName": "Meters", "connectivityType": "ShareableCloud", "connectionDetails": {"type": connector, "path": "fixture"}}
    _fabric(tenant, held)
    datasource.run("new", None, "Meters", "relational", None, None, None, None)
    _add(tenant, capsys, held, "Meters")
    cells, lake = _source_cells(), SourceLake()
    expected = {("north.zone", "meter"): [17], ("north", "zone.meter"): [220, 240]}
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        for (schema, table), values in expected.items():
            db.execute(f"ATTACH DATABASE ':memory:' AS \"{schema}\"")
            qualified = f'"{schema}"."{table}"'
            db.execute(f'CREATE TABLE {qualified}(sample_id INTEGER PRIMARY KEY, reading INTEGER, prior_id INTEGER REFERENCES "{table}"(sample_id))')
            db.executemany(f"INSERT INTO {qualified} VALUES(?,?,?)", [(i, v, i) for i, v in enumerate(values, 1)])
            assert [r[0] for r in db.execute(f"SELECT reading FROM {qualified} ORDER BY sample_id")] == values
        runs = []
        queries = []

        def query(q):
            queries.append(q["query"])
            return [dict(r) for r in db.execute(q["query"])]

        def pipeline(body):
            result = drive_pipeline(cells, lake, body, query)
            runs.append(result)
            return result

        tenant.kit = pipeline
        argv = ["connection", "discover", cid, "--workspace", WS]
        code, allow, err = drive(argv, tenant, capsys, authorize=False)
        assert code == 0, err
        code, plan, err = drive(allow["needs_user"]["then"][1:], tenant, capsys, authorize=False)
        assert code == 0 and "needs_user" in plan, err
        labels = {(r["schema_name"], r["object_name"]): r["source"] for r in runs[-1]["tables"]}
        assert set(labels) == set(expected) and len(set(labels.values())) == 2
        assert all(label in plan["needs_user"]["text"] for label in labels.values())
        code, fresh, err = drive(plan["needs_user"]["then"][1:], tenant, capsys)
        assert code == 0 and fresh["status"] == "ok" and fresh["tables"] == 2, err
        measured = runs[-1]
        for pair, values in expected.items():
            label = labels[pair]
            (table,) = [r for r in measured["tables"] if r["source"] == label]
            assert (table["schema_name"], table["object_name"], table["rows_profiled"]) == (*pair, len(values))
            (column,) = [c for c in measured["columns"] if c["source"] == label and c["column_name"] == "reading"]
            assert (int(column["min_value"]), int(column["max_value"])) == (min(values), max(values))
            assert {int(v["value"]) for v in measured["values"] if v["source"] == label and v["column_name"] == "reading"} == set(values)
            assert any(
                r["from_source"] == r["to_source"] == label and r["from_columns"] == "prior_id" and r["outcome"] == "enforced"
                for r in measured["relationships"]
            )
        profile = connection.home(catalog_root, cid) / WORK_DIR / DISCOVERY_DIR / "profile.json"
        saved = profile.read_bytes()
        published = json.loads(saved)
        assert {(j["from"], j["to"]) for j in published["joins"]} >= {(f"{v}[prior_id]", f"{v}[sample_id]") for v in labels.values()}
        assert {(t["name"], t["source"]["Schema"], t["source"]["Item"]) for t in published["tables"]} == {(v, *k) for k, v in labels.items()}
        before = len(queries)
        code, reused, err = drive(argv, tenant, capsys)
        assert code == 0 and reused["tables"] == 2 and len(queries) == before, err
        assert all(runs[-1][k] == measured[k] for k in measured["stored"]["contents"])
        assert profile.read_bytes() == saved
        versions = next(v for path, v in lake.delta.items() if path.endswith("/tables"))
        legacy_rows = versions[measured["stored"]["contents"]["tables"]]
        legacy_rows[:] = [dict(legacy_rows[-1], source="north.zone.meter", item="north.zone.meter")]
        code, recovered, err = drive(argv, tenant, capsys)
        assert code == 0 and recovered["tables"] == 2 and len(queries) > before, err
        assert runs[-1]["stored"]["contents"]["tables"] > measured["stored"]["contents"]["tables"]
        assert profile.read_bytes() == saved
