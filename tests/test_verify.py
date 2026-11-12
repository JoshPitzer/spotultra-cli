import json
import re
from dataclasses import FrozenInstanceError

import pytest

from spotultra.commands.develop import verify
from spotultra.commands.shared import publish, target
from spotultra.core.project import load
from spotultra.core.report import query as report_query
from spotultra.errors import ServiceError


def _xmla_only(original):
    return lambda section, key: "powerbi://example" if key == "powerbi_xmla" else original(section, key)


def _rows(query: str) -> list[dict]:
    if "SUMMARIZECOLUMNS" in query:
        return [{"x": 1}]
    return [{name: 1 for name in re.findall(r'"(\w+)", ', query)}]


@pytest.fixture
def built(project_dir, monkeypatch):
    monkeypatch.setattr(target.fabric, "workspace_id", lambda w: "ws")
    monkeypatch.setattr(target.fabric, "find", lambda *a: "model")
    return load(project_dir)


@pytest.fixture
def built_report(project_dir, report_dir, monkeypatch):
    monkeypatch.setattr(publish.config, "get", _xmla_only(publish.config.get))
    monkeypatch.setattr(target.fabric, "workspace_id", lambda w: "ws")
    monkeypatch.setattr(target.fabric, "find", lambda *a: "model")
    model, _ = publish.load_model(load(project_dir))
    publish.build_report(load(report_dir), model=model)
    return load(report_dir)


def _stub(monkeypatch, fail=lambda q: False, rows=_rows):
    sent = []

    def execute(workspace, model, query):
        sent.append(query)
        if fail(query):
            raise ServiceError("boom")
        return rows(query)

    monkeypatch.setattr(verify.powerbi, "execute_dax", execute)
    return sent


def test_measure_only_visuals_merge_by_filter_set(built_report):
    folder = next(built_report.path("build").glob("*.Report"))
    singles = list(report_query.visual_queries(folder))
    units = report_query.grouped_queries(folder)
    measure_only = [label for label, q in singles if q.startswith("EVALUATE CALCULATETABLE(ROW(")]
    assert len(measure_only) == 4
    groups = [u for u in units if u["visuals"][0]["aliases"] is not None]
    assert len(groups) == 2 and len(units) == len(singles) - len(measure_only) + 2
    overview = next(u for u in groups if len(u["visuals"]) == 3)
    assert overview["query"].count("[Revenue]") == 1 and overview["query"].count("[Orders (card)]") == 1
    assert sorted(a for v in overview["visuals"] for a in v["aliases"]) == ["m0", "m0", "m1"]


def test_grouped_results_match_one_query_per_visual(built_report, monkeypatch):
    folder = next(built_report.path("build").glob("*.Report"))
    _stub(monkeypatch)
    grouped = verify._visuals(lambda q: verify.powerbi.execute_dax("ws", "model", q), folder, 10)
    single = {"ok": 0, "empty": [], "errors": [], "slow": []}
    for visual, q in report_query.visual_queries(folder):
        verify._tally(single, visual, _rows(q))
    assert grouped == single and grouped["ok"] == len(list(report_query.visual_queries(folder)))


def test_failing_group_falls_back_per_visual(built_report, monkeypatch):
    folder = next(built_report.path("build").glob("*.Report"))
    sent = _stub(monkeypatch, fail=lambda q: "[Orders (card)]" in q and "SUMMARIZECOLUMNS" not in q)
    result = verify._visuals(lambda q: verify.powerbi.execute_dax("ws", "model", q), folder, 10)
    assert len(result["errors"]) == 1 and result["errors"][0]["type"] == "cardVisual"
    assert result["ok"] == len(list(report_query.visual_queries(folder))) - 1
    assert len(sent) == len(report_query.grouped_queries(folder)) + 3


def test_checks_batch_in_twelves_and_fall_back_per_check(built, monkeypatch):
    lines = [f'- {{name: c{i}, dax: "{i}", expect: 1, source: structural}}' for i in range(12)] + [
        '- {name: broken, dax: "BAD()", expect: 1, source: structural}'
    ]
    built.path("checks.yaml").write_text("\n".join(lines) + "\n")
    sent = _stub(monkeypatch, fail=lambda q: "BAD()" in q)
    result = verify.run(built, include_report=False, full=True)
    statuses = [c["status"] for c in result["checks"]]
    assert statuses == ["pass"] * 12 + ["error"]
    assert len([q for q in sent if '"c0"' in q or '"v"' in q]) == 3


def test_summary_prints_counts_and_failures_and_writes_details(built, built_report, monkeypatch):
    built.path("checks.yaml").write_text('- {name: ok, dax: "1", expect: 1, source: structural}\n- {name: off, dax: "2", expect: 5, source: structural}\n')
    _stub(monkeypatch)
    result = verify.run(built)
    assert result["checks"]["passed"] == 1 and [c["name"] for c in result["checks"]["failed"]] == ["off"]
    assert "visuals" not in result and result["queries"] > 0
    details = json.loads((built.path(".spotultra") / "verify.json").read_text())
    assert len(details["checks"]) == 2 and details["queries"] == result["queries"]
    shown = verify.run(built_report)
    assert shown["visuals"]["errors"] == [] and shown["queries"] > 0 and "checks" not in shown
    assert json.loads((built_report.path(".spotultra") / "verify.json").read_text())["queries"] == shown["queries"]


def _blank_orders(query: str) -> list[dict]:
    if "SUMMARIZECOLUMNS" in query:
        return [{"x": 1}]
    return [{alias: None if ref == "[Orders (card)]" else 1 for alias, ref in re.findall(r'"(\w+)", (\[[^\]]+\])', query)}]


def _no_order_rows(query: str) -> list[dict]:
    return [] if "'Order'[Id]" in query else _rows(query)


def test_empty_card_in_merged_group_names_only_its_measure(built_report, monkeypatch):
    _stub(monkeypatch, rows=_blank_orders)
    result = verify.run(built_report, parts=("visuals",))
    assert result["visuals"]["empty"] == ["Overview / cardVisual [Orders (card)]: BLANK"]


def test_visual_with_columns_and_no_rows_names_title_and_fields(built_report, monkeypatch):
    _stub(monkeypatch, rows=_no_order_rows)
    result = verify.run(built_report, parts=("visuals",))
    assert result["visuals"]["empty"] == ['Overview / tableEx "Orders" [Id, Revenue]: no rows']


def test_query_error_names_title_fields_and_message(built_report, monkeypatch):
    _stub(monkeypatch, fail=lambda q: "'Order'[Id]" in q)
    result = verify.run(built_report, parts=("visuals",))
    assert result["visuals"]["errors"] == ['Overview / tableEx "Orders" [Id, Revenue]: boom']


def test_details_keep_structured_entries(built_report, monkeypatch):
    _stub(monkeypatch, rows=_blank_orders)
    verify.run(built_report, parts=("visuals",))
    details = json.loads((built_report.path(".spotultra") / "verify.json").read_text())
    entry = details["visuals"]["empty"][0]
    assert entry == {
        "page": "Overview",
        "type": "cardVisual",
        "title": None,
        "name": entry["name"],
        "fields": ["Orders (card)"],
        "measures": ["Orders (card)"],
        "detail": "BLANK",
    }


def test_visual_descriptor_is_hashable_and_immutable(built_report):
    folder = next(built_report.path("build").glob("*.Report"))
    visual, _ = next(report_query.visual_queries(folder))
    assert {visual: 1}[visual] == 1
    with pytest.raises(FrozenInstanceError):
        visual.title = "changed"


def test_visual_queries_sent_match_grouped_units(built_report, monkeypatch):
    folder = next(built_report.path("build").glob("*.Report"))
    _stub(monkeypatch)
    result = verify.run(built_report, parts=("visuals",))
    assert result["queries"] == len(report_query.grouped_queries(folder))


def _with_calculated_columns(project):
    path = project.path("model.yaml")
    tag = "      Tag: {type: string, expr: 'Customer[Segment] & \"!\"'}\n"
    added = "      SegmentSort: int64 hidden\n" + tag + "      Broken: {type: int64, expr: 'Order[Amount]'}\n"
    path.write_text(path.read_text().replace("      SegmentSort: int64 hidden\n", added))


def test_failing_calculated_column_probe_is_named_with_its_error(built, monkeypatch):
    _with_calculated_columns(built)
    sent = _stub(monkeypatch, fail=lambda q: "'Customer'[Broken]" in q)
    result = verify.run(built, include_report=False)
    assert result["column_errors"] == {"Customer[Broken]": "boom"} and result["measure_errors"] == {}
    probes = [q for q in sent if "FILTER(VALUES(" in q]
    assert probes == [
        "EVALUATE ROW(\"c0\", COUNTROWS(FILTER(VALUES('Customer'[Tag]), TRUE())), \"c1\", COUNTROWS(FILTER(VALUES('Customer'[Broken]), TRUE())))",
        "EVALUATE ROW(\"v\", COUNTROWS(FILTER(VALUES('Customer'[Tag]), TRUE())))",
        "EVALUATE ROW(\"v\", COUNTROWS(FILTER(VALUES('Customer'[Broken]), TRUE())))",
    ]
    assert sent.index(probes[0]) < min(i for i, q in enumerate(sent) if "[Revenue]" in q)
    details = json.loads((built.path(".spotultra") / "verify.json").read_text())
    assert details["column_errors"] == {"Customer[Broken]": "boom"}


def test_model_without_calculated_columns_reports_no_column_errors(built, monkeypatch):
    sent = _stub(monkeypatch)
    assert verify.run(built, include_report=False)["column_errors"] == {}
    assert not [q for q in sent if "FILTER(VALUES(" in q]


def test_shaped_checks_query_groups_sets_and_ranges(built, monkeypatch):
    built.path("checks.yaml").write_text(
        '- {name: segs, column: "Customer[Segment]", in: [A, B], source: structural}\n'
        '- {name: ids, column: "Customer[Id]", between: [1, 9], source: structural}\n'
        '- {name: rev, dax: "[Revenue]", by: "Customer[Segment]", expect: nonblank, source: structural}\n'
        '- {name: total, dax: "[Revenue]", expect: 1, source: structural}\n'
        '- {name: per seg, dax: "[Revenue]", by: "Customer[Segment]", expect: 5, source: structural}\n'
    )

    def rows(query):
        if 'NOT \'Customer\'[Segment] IN {"A", "B"}' in query:
            return [{"Customer[Segment]": "Z", "v": 3}]
        if '"lo", MIN' in query:
            return [{"lo": 0, "hi": 9}]
        if "SUMMARIZECOLUMNS('Customer'[Segment]" in query:
            return [{"Customer[Segment]": "A", "v": 5}, {"Customer[Segment]": "B", "v": None}]
        return [{"c0": 1}]

    sent = _stub(monkeypatch, rows=rows)
    result = verify.run(built, include_report=False, full=True, parts=("checks",))
    by_name = {c["name"]: c for c in result["checks"]}
    assert [c["name"] for c in result["checks"]] == ["segs", "ids", "rev", "total", "per seg"]
    assert by_name["segs"]["status"] == "FAIL" and by_name["segs"]["detail"] == "other values: Z (3)"
    assert by_name["ids"]["status"] == "FAIL" and by_name["ids"]["got"] == [0, 9]
    assert by_name["rev"]["status"] == "FAIL" and by_name["rev"]["detail"] == "1 of 2 groups: B (BLANK)"
    assert by_name["total"]["status"] == "pass"
    assert by_name["per seg"]["status"] == "FAIL" and by_name["per seg"]["detail"] == "1 of 2 groups: B (BLANK)"
    assert any("COUNTROWS('Customer')" in q for q in sent) and any(q.startswith('EVALUATE ROW("c0", [Revenue]') for q in sent)


def test_scalar_nonblank_expectation(built, monkeypatch):
    built.path("checks.yaml").write_text(
        '- {name: present, dax: "[Revenue]", expect: nonblank, source: structural}\n- {name: missing, dax: "[Orders]", expect: nonblank, source: structural}\n'
    )
    _stub(monkeypatch, rows=lambda q: [{"c0": 5, "c1": None}])
    result = verify.run(built, include_report=False, full=True, parts=("checks",))
    assert [(c["status"], c.get("detail")) for c in result["checks"]] == [("pass", None), ("FAIL", "got: BLANK")]


def test_shaped_checks_pass_and_in_uses_typed_literals(built, monkeypatch):
    built.path("checks.yaml").write_text(
        '- {name: ids, column: "Customer[Id]", in: [1, 2], source: structural}\n- {name: rev, dax: "[Revenue]", by: "Customer[Segment]", source: structural}\n'
    )
    sent = _stub(monkeypatch, rows=lambda q: [] if " IN {" in q else [{"Customer[Segment]": "A", "v": 5}])
    result = verify.run(built, include_report=False, full=True, parts=("checks",))
    assert [c["status"] for c in result["checks"]] == ["pass", "pass"] and result["checks"][1]["detail"] == "1 groups"
    assert any("NOT 'Customer'[Id] IN {1, 2}" in q for q in sent)


def test_summary_explains_empty_visuals_only_when_there_are_some():
    base = {"model": "M", "measures": 1, "queries": 1, "visuals": {"ok": 2, "empty": [], "errors": []}}
    assert "empty_means" not in verify.summary(base, "d")["visuals"]
    entry = {"page": "P", "type": "cardVisual", "title": "", "fields": ["[X]"], "measures": ["[X]"], "detail": "BLANK"}
    out = verify.summary({**base, "visuals": {"ok": 1, "empty": [entry], "errors": []}}, "d")["visuals"]
    assert out["empty_means"] == verify.EMPTY_MEANS and "not a failure" in out["empty_means"]


def test_in_check_can_allow_blank(built, monkeypatch):
    built.path("checks.yaml").write_text(
        '- {name: strict, column: "Customer[Segment]", in: [A, B], source: structural}\n'
        '- {name: lenient, column: "Customer[Segment]", in: [A, B], blank: true, source: structural}\n'
    )
    sent = _stub(monkeypatch, rows=lambda q: [] if "NOT ISBLANK" in q else [{"Customer[Segment]": None, "v": 4}])
    result = verify.run(built, include_report=False, full=True, parts=("checks",))
    assert [(c["name"], c["status"]) for c in result["checks"]] == [("strict", "FAIL"), ("lenient", "pass")]
    assert result["checks"][0]["detail"] == "other values: BLANK (4)"
    assert any("NOT ISBLANK('Customer'[Segment]) && NOT 'Customer'[Segment] IN" in q for q in sent)


def test_summary_counts_queried_visuals():
    out = verify.summary({"model": "M", "measures": 1, "queries": 1, "visuals": {"ok": 2, "empty": [], "errors": []}}, "d")["visuals"]
    assert out["queried"] == 2 and "built" in out["not_queried"]


def test_slow_visual_is_reported_with_its_seconds(built_report, monkeypatch):
    folder = next(built_report.path("build").glob("*.Report"))
    _stub(monkeypatch)
    result = verify._visuals(lambda q: verify.powerbi.execute_dax("ws", "model", q), folder, 0)
    assert len(result["slow"]) == len(list(report_query.visual_queries(folder)))
    out = verify.summary({"model": "M", "measures": 1, "queries": 1, "visuals": result}, "d")["visuals"]
    assert out["slow"][0].endswith(" s") and "readers wait" in out["slow_means"]
    quiet = verify.summary({"model": "M", "measures": 1, "queries": 1, "visuals": {"ok": 1, "empty": [], "errors": []}}, "d")["visuals"]
    assert "slow" not in quiet
