import json
import re
from dataclasses import FrozenInstanceError

import pytest
import yaml
from catalog_test_support import BOUND_MODEL, WORKSPACE
from exchange_test_support import replay

from spotultra import config, datafiles
from spotultra.commands.develop import verify
from spotultra.commands.shared import state, target
from spotultra.commands.shared.publish import building, loading
from spotultra.commands.shared.session import opening
from spotultra.core import storage
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.report import pbir
from spotultra.core.report import query as report_query
from spotultra.exchange import layout

MODEL_ID = "00000000-0000-4000-8000-0000000000d1"


def _xmla_only(original):
    return lambda section, key: "powerbi://example" if key == "powerbi_xmla" else original(section, key)


def _rows(query: str) -> list[dict]:
    if "SUMMARIZECOLUMNS" in query:
        return [{"x": 1}]
    return [{name: 1 for name in re.findall(r'"(\w+)", ', query)}]


@pytest.fixture
def built(project_dir):
    project = opening.open_project(project_dir)
    state.record(project, "semantic_model", item_id=MODEL_ID, workspace_id=WORKSPACE, name="Shop")
    return project


@pytest.fixture
def built_report(project_dir, report_dir, tenant, monkeypatch):
    monkeypatch.setattr(config, "get", _xmla_only(config.get))
    model, _ = loading.load_model(opening.open_project(project_dir))
    replay(tenant, report_dir, lambda project, work: building.build_report(project, work, model=model, bound=target.resolve(project)), command="report")
    tenant.calls.clear()
    return opening.open_project(report_dir)


def _stub(tenant, fail=lambda q: False, rows=_rows):
    sent = []

    def execute(query):
        sent.append(query)
        if fail(query):
            raise Exception("boom")
        return rows(query)

    tenant.query = execute
    return sent


def _verify(tenant, project, **options):
    return replay(tenant, project.dir, lambda found, work: verify.run(found, work, **options), command="verify")


def test_measure_only_visuals_merge_by_filter_set(built_report):
    folder = built_report.path("build") / "Report"
    singles = list(report_query.visual_queries(folder))
    units = report_query.grouped_queries(folder)
    measure_only = [label for label, q in singles if q.startswith("EVALUATE CALCULATETABLE(ROW(")]
    assert len(measure_only) == 2
    groups = [u for u in units if u["visuals"][0]["aliases"] is not None]
    assert len(groups) == 1 and len(units) == len(singles) - len(measure_only) + 1
    overview = groups[0]
    assert len(overview["visuals"]) == 2 and overview["query"].count("[Revenue]") == 1 and overview["query"].count("[Orders (card)]") == 1
    assert sorted(a for v in overview["visuals"] for a in v["aliases"]) == ["m0", "m1"]


def test_grouped_results_match_one_query_per_visual(built_report, tenant):
    folder = built_report.path("build") / "Report"
    _stub(tenant)
    grouped = _verify(tenant, built_report, full=True, parts=("visuals",))["visuals"]
    single = {"ok": 0, "empty": [], "errors": [], "slow": []}
    for visual, q in report_query.visual_queries(folder):
        verify._tally(single, visual, _rows(q))
    assert grouped == single and grouped["ok"] == len(list(report_query.visual_queries(folder)))


def test_failing_group_falls_back_per_visual(built_report, tenant):
    folder = built_report.path("build") / "Report"
    sent = _stub(tenant, fail=lambda q: "[Orders (card)]" in q and "SUMMARIZECOLUMNS" not in q)
    result = _verify(tenant, built_report, full=True, parts=("visuals",))["visuals"]
    assert len(result["errors"]) == 1 and result["errors"][0]["type"] == "cardVisual"
    assert result["ok"] == len(list(report_query.visual_queries(folder))) - 1
    assert len(sent) == len(report_query.grouped_queries(folder)) + 2


def test_checks_batch_in_twelves_and_fall_back_per_check(built, tenant):
    lines = [f'- {{name: c{i}, dax: "{i}", expect: 1, source: structural}}' for i in range(12)] + [
        '- {name: broken, dax: "BAD()", expect: 1, source: structural}'
    ]
    built.path("checks.yaml").write_text("\n".join(lines) + "\n")
    sent = _stub(tenant, fail=lambda q: "BAD()" in q)
    result = _verify(tenant, built, include_report=False, full=True)
    statuses = [c["status"] for c in result["checks"]]
    assert statuses == ["pass"] * 12 + ["error"]
    assert len([q for q in sent if '"c0"' in q or '"v"' in q]) == 3
    assert tenant.calls == [("run_queries", {"workspace": WORKSPACE, "item": MODEL_ID})]


def test_summary_prints_counts_and_failures_and_writes_details(built, built_report, tenant):
    built.path("checks.yaml").write_text('- {name: ok, dax: "1", expect: 1, source: structural}\n- {name: off, dax: "2", expect: 5, source: structural}\n')
    _stub(tenant)
    result = _verify(tenant, built)
    assert result["checks"]["passed"] == 1 and [c["name"] for c in result["checks"]["failed"]] == ["off"]
    assert "visuals" not in result and result["queries"] > 0
    details = json.loads((built.work / "verify.json").read_text())
    assert len(details["checks"]) == 2 and details["queries"] == result["queries"]
    shown = _verify(tenant, built_report)
    assert shown["visuals"]["errors"] == [] and shown["queries"] > 0 and "checks" not in shown
    assert json.loads((built_report.work / "verify.json").read_text())["queries"] == shown["queries"]


def _blank_orders(query: str) -> list[dict]:
    if "SUMMARIZECOLUMNS" in query:
        return [{"x": 1}]
    return [{alias: None if ref == "[Orders (card)]" else 1 for alias, ref in re.findall(r'"(\w+)", (\[[^\]]+\])', query)}]


def _no_order_rows(query: str) -> list[dict]:
    return [] if "'Order'[Id]" in query else _rows(query)


def test_empty_card_in_merged_group_names_only_its_measure(built_report, tenant):
    _stub(tenant, rows=_blank_orders)
    result = _verify(tenant, built_report, parts=("visuals",))
    assert result["visuals"]["empty"] == ["Overview / cardVisual [Orders (card)]: BLANK"]


def test_visual_with_columns_and_no_rows_names_title_and_fields(built_report, tenant):
    _stub(tenant, rows=_no_order_rows)
    result = _verify(tenant, built_report, parts=("visuals",))
    assert result["visuals"]["empty"] == ['Overview / tableEx "Orders" [Id, Revenue]: no rows']


def test_query_error_names_title_fields_and_message(built_report, tenant):
    _stub(tenant, fail=lambda q: "'Order'[Id]" in q)
    result = _verify(tenant, built_report, parts=("visuals",))
    assert result["visuals"]["errors"] == ['Overview / tableEx "Orders" [Id, Revenue]: boom']


class _Coded(Exception):
    def __init__(self, message: str, error_code: str | None):
        super().__init__(message)
        self.error_code = error_code


@pytest.mark.parametrize(("code", "guided"), [("3242262754", True), ("3241803821", False), (None, False)])
def test_a_query_error_with_a_known_code_carries_its_guidance(built_report, tenant, code, guided):
    message = "Unable to convert an M query in table 'Order' into a native source query." + " Details." * 50

    def execute(query):
        if "'Order'[Id]" in query:
            raise _Coded(message, code)
        return _rows(query)

    tenant.query = execute
    [error] = _verify(tenant, built_report, parts=("visuals",))["visuals"]["errors"]
    advice = layout.texts()["known_errors"]["codes"]["3242262754"]
    shown = f'Overview / tableEx "Orders" [Id, Revenue]: {message}'
    assert error == (f"{shown}\n{advice}" if guided else shown)
    assert ("give the column `source_type: true`" in error) is guided


def test_details_keep_structured_entries(built_report, tenant):
    _stub(tenant, rows=_blank_orders)
    _verify(tenant, built_report, parts=("visuals",))
    details = json.loads((built_report.work / "verify.json").read_text())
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
    folder = built_report.path("build") / "Report"
    visual, _ = next(report_query.visual_queries(folder))
    assert {visual: 1}[visual] == 1
    with pytest.raises(FrozenInstanceError):
        visual.title = "changed"


def test_visual_queries_sent_match_grouped_units(built_report, tenant):
    folder = built_report.path("build") / "Report"
    _stub(tenant)
    result = _verify(tenant, built_report, parts=("visuals",))
    assert result["queries"] == len(report_query.grouped_queries(folder))
    bound = {"workspace": WORKSPACE, "item": BOUND_MODEL}
    assert tenant.calls == [("read_model", bound), ("run_queries", bound)] and result["model"] == tenant.model["name"]


def _with_calculated_columns(project):
    path = project.path("model.yaml")
    tag = "      Tag: {type: string, expr: 'Customer[Segment] & \"!\"'}\n"
    added = "      SegmentSort: int64 hidden\n" + tag + "      Broken: {type: int64, expr: 'Order[Amount]'}\n"
    path.write_text(path.read_text().replace("      SegmentSort: int64 hidden\n", added))


def test_failing_calculated_column_probe_is_named_with_its_error(built, tenant):
    _with_calculated_columns(built)
    sent = _stub(tenant, fail=lambda q: "'Customer'[Broken]" in q)
    result = _verify(tenant, built, include_report=False)
    assert result["column_errors"] == {"Customer[Broken]": "boom"} and result["measure_errors"] == {}
    probes = [q for q in sent if "FILTER(VALUES(" in q]
    assert probes == [
        "EVALUATE ROW(\"c0\", COUNTROWS(FILTER(VALUES('Customer'[Tag]), TRUE())), \"c1\", COUNTROWS(FILTER(VALUES('Customer'[Broken]), TRUE())))",
        "EVALUATE ROW(\"v\", COUNTROWS(FILTER(VALUES('Customer'[Tag]), TRUE())))",
        "EVALUATE ROW(\"v\", COUNTROWS(FILTER(VALUES('Customer'[Broken]), TRUE())))",
    ]
    assert sent.index(probes[0]) < min(i for i, q in enumerate(sent) if "[Revenue]" in q)
    details = json.loads((built.work / "verify.json").read_text())
    assert details["column_errors"] == {"Customer[Broken]": "boom"}


LAKE = """
name: Shop
expressions:
  Lake: 'AzureStorage.DataLake("https://onelake.dfs.fabric.microsoft.com/w/l", [HierarchicalNavigation = true])'
  Warehouse: 'Sql.Database("endpoint.example", "wh")'
tables:
  Customer:
    entity: DimCustomer
    expression: Lake
    columns:
      Id: {from: CustomerID, type: int64}
      Segment: {from: SegmentName}
  Order:
    m: 'Warehouse{[Schema = "dbo", Item = "FactOrder"]}[Data]'
    mode: directQuery
    columns:
      Id: int64
      Amount: decimal
measures_table: Order
measures:
  - {name: Revenue, expr: "SUM(Order[Amount])"}
"""


def _probes(sent: list[str]) -> set[str]:
    return {probe for q in sent for probe in re.findall(r"VALUES\(('\w+'\[\w+\])\)", q)}


@pytest.mark.parametrize("mode", ["directQuery"])
def test_the_columns_of_a_table_read_at_query_time_are_probed_and_import_columns_are_not(built, tenant, mode):
    path = built.path("model.yaml")
    path.write_text(path.read_text().replace("  Customer:\n", f"  Customer:\n    mode: {mode}\n"))
    sent = _stub(tenant)
    assert _verify(tenant, built, include_report=False)["column_errors"] == {}
    assert _probes(sent) == {"'Customer'[Id]", "'Customer'[Segment]", "'Customer'[SegmentSort]"}


def test_direct_lake_and_directquery_columns_are_probed_and_a_column_the_source_lacks_is_named(built, tenant):
    built.path("model.yaml").write_text(LAKE)
    sent = _stub(tenant, fail=lambda q: "'Order'[Amount]" in q)
    result = _verify(tenant, built, include_report=False)
    assert _probes(sent) == {"'Customer'[Id]", "'Customer'[Segment]", "'Order'[Id]", "'Order'[Amount]"}
    assert result["column_errors"] == {"Order[Amount]": "boom"}


def test_model_without_calculated_columns_reports_no_column_errors(built, tenant):
    sent = _stub(tenant)
    assert _verify(tenant, built, include_report=False)["column_errors"] == {}
    assert not [q for q in sent if "FILTER(VALUES(" in q]


def test_shaped_checks_query_groups_sets_and_ranges(built, tenant):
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

    sent = _stub(tenant, rows=rows)
    result = _verify(tenant, built, include_report=False, full=True, parts=("checks",))
    by_name = {c["name"]: c for c in result["checks"]}
    assert [c["name"] for c in result["checks"]] == ["segs", "ids", "rev", "total", "per seg"]
    assert by_name["segs"]["status"] == "FAIL" and by_name["segs"]["detail"] == "other values:\nZ (3)"
    assert by_name["segs"]["expect"] == "values in:\nA\nB"
    assert by_name["ids"]["status"] == "FAIL" and by_name["ids"]["got"] == [0, 9]
    assert by_name["rev"]["status"] == "FAIL" and by_name["rev"]["detail"] == "1 of 2 groups:\nB (BLANK)"
    assert by_name["total"]["status"] == "pass"
    assert by_name["per seg"]["status"] == "FAIL" and by_name["per seg"]["detail"] == "1 of 2 groups:\nB (BLANK)"
    assert any("COUNTROWS('Customer')" in q for q in sent) and any(q.startswith('EVALUATE ROW("c0", [Revenue]') for q in sent)


def test_checks_list_every_offending_value_and_failed_group(built, tenant):
    built.path("checks.yaml").write_text(
        '- {name: allowed, column: "Customer[Segment]", in: [A], source: structural}\n'
        '- {name: grouped, dax: "[Revenue]", by: "Customer[Segment]", expect: 0, source: structural}\n'
    )
    rows = [{"Customer[Segment]": f"Segment {i}", "v": i} for i in range(1, 15)]
    _stub(tenant, rows=lambda query: rows if " IN {" in query else [*rows, {"Customer[Segment]": "A", "v": 0}])
    allowed, grouped = _verify(tenant, built, include_report=False, full=True, parts=("checks",))["checks"]
    details = [f"Segment {i} ({i})" for i in range(1, 15)]
    assert allowed["got"] == grouped["got"] == 14
    assert allowed["detail"].splitlines() == ["other values:", *details]
    assert grouped["detail"].splitlines() == ["14 of 15 groups:", *details]


def test_scalar_nonblank_expectation(built, tenant):
    built.path("checks.yaml").write_text(
        '- {name: present, dax: "[Revenue]", expect: nonblank, source: structural}\n- {name: missing, dax: "[Orders]", expect: nonblank, source: structural}\n'
    )
    _stub(tenant, rows=lambda q: [{"c0": 5, "c1": None}])
    result = _verify(tenant, built, include_report=False, full=True, parts=("checks",))
    assert [(c["status"], c.get("detail")) for c in result["checks"]] == [("pass", None), ("FAIL", "got: BLANK")]


def test_shaped_checks_pass_and_in_uses_typed_literals(built, tenant):
    built.path("checks.yaml").write_text(
        '- {name: ids, column: "Customer[Id]", in: [1, 2], source: structural}\n- {name: rev, dax: "[Revenue]", by: "Customer[Segment]", source: structural}\n'
    )
    sent = _stub(tenant, rows=lambda q: [] if " IN {" in q else [{"Customer[Segment]": "A", "v": 5}])
    result = _verify(tenant, built, include_report=False, full=True, parts=("checks",))
    assert [c["status"] for c in result["checks"]] == ["pass", "pass"] and result["checks"][1]["detail"] == "1 groups"
    assert result["checks"][0]["expect"] == "values in:\n1\n2"
    assert any("NOT 'Customer'[Id] IN {1, 2}" in q for q in sent)


def test_summary_explains_empty_visuals_only_when_there_are_some():
    base = {"model": "M", "measures": 1, "queries": 1, "visuals": {"ok": 2, "empty": [], "errors": []}}
    assert "empty_means" not in verify.summary(base, "d")["visuals"]
    entry = {"page": "P", "type": "cardVisual", "title": "", "fields": ["[X]"], "measures": ["[X]"], "detail": "BLANK"}
    out = verify.summary({**base, "visuals": {"ok": 1, "empty": [entry], "errors": []}}, "d")["visuals"]
    assert out["empty_means"] == config.data(*datafiles.MESSAGES_DEVELOP)["verify"]["empty_means"] and "not a failure" in out["empty_means"]


def test_in_check_can_allow_blank(built, tenant):
    built.path("checks.yaml").write_text(
        '- {name: strict, column: "Customer[Segment]", in: [A, B], source: structural}\n'
        '- {name: lenient, column: "Customer[Segment]", in: [A, B], blank: true, source: structural}\n'
    )
    sent = _stub(tenant, rows=lambda q: [] if "NOT ISBLANK" in q else [{"Customer[Segment]": None, "v": 4}])
    result = _verify(tenant, built, include_report=False, full=True, parts=("checks",))
    assert [(c["name"], c["status"]) for c in result["checks"]] == [("strict", "FAIL"), ("lenient", "pass")]
    assert result["checks"][0]["detail"] == "other values:\nBLANK (4)"
    assert any("NOT ISBLANK('Customer'[Segment]) && NOT 'Customer'[Segment] IN" in q for q in sent)


def test_summary_counts_queried_visuals():
    out = verify.summary({"model": "M", "measures": 1, "queries": 1, "visuals": {"ok": 2, "empty": [], "errors": []}}, "d")["visuals"]
    assert out["queried"] == 2 and "built" in out["not_queried"]


def test_summary_says_how_many_slicer_defaults_verify_did_not_apply():
    held = {"ok": 1, "empty": [], "errors": [], "slicer_defaults": 2}
    out = verify.summary({"model": "M", "measures": 1, "queries": 1, "visuals": held}, "d")["visuals"]
    assert out["slicer_defaults"].startswith("2 not applied by verify")
    quiet = verify.summary({"model": "M", "measures": 1, "queries": 1, "visuals": {"ok": 1, "empty": [], "errors": []}}, "d")["visuals"]
    assert "slicer_defaults" not in quiet


def test_slicer_defaults_counts_the_slicers_holding_a_selection(tmp_path):
    default = pbir.categorical_filter("default", "Customer", "Segment", ["'A'"])["filter"]
    other = pbir.categorical_filter("p1_pf0", "Customer", "Region", ["'West'"])
    held = {"name": "p1_v01", "visual": {"visualType": "slicer", "objects": {"general": [{"properties": {"filter": {"filter": default}}}]}}}
    card = pbir.field_card("p1_v02_slicer", "Customer", "Region")
    free = {"name": "p1_v02", "visual": {"visualType": "slicer", "objects": {"general": [{"properties": {}}]}}, "filterConfig": {"filters": [card, other]}}
    files = {
        "definition/pages/p1/page.json": json.dumps({"name": "p1", "displayName": "Overview"}).encode(),
        "definition/pages/p1/visuals/p1_v01/visual.json": json.dumps(held).encode(),
        "definition/pages/p1/visuals/p1_v02/visual.json": json.dumps(free).encode(),
    }
    folder = storage.write_item(tmp_path / "Report", files, "Report", "Shop")
    assert report_query.slicer_defaults(folder) == 1


def test_auto_field_cards_are_not_queried_as_filters(tmp_path):
    card = pbir.field_card("p1_v01_slicer", "Customer", "Region")
    chosen = pbir.categorical_filter("p1_v01_f0", "Customer", "Segment", ["'A'"])
    measure = {"field": pbir.field("Measure", "_Measures", "Revenue"), "queryRef": "_Measures.Revenue", "nativeQueryRef": "Revenue"}
    visual = {"visualType": "cardVisual", "query": {"queryState": {"Data": {"projections": [measure]}}}}
    container = {"name": "p1_v01", "visual": visual, "filterConfig": {"filters": [card, chosen]}}
    files = {
        "definition/pages/p1/page.json": json.dumps({"name": "p1", "displayName": "Overview", "filterConfig": {"filters": [card]}}).encode(),
        "definition/pages/p1/visuals/p1_v01/visual.json": json.dumps(container).encode(),
    }
    folder = storage.write_item(tmp_path / "Report", files, "Report", "Shop")
    [(_, query)] = report_query.visual_queries(folder)
    assert query.count("KEEPFILTERS") == 1 and "'Customer'[Segment]" in query and "Region" not in query
    assert report_query.slicer_defaults(folder) == 0


def test_slow_visual_is_reported_with_its_seconds(built_report, tenant):
    folder = built_report.path("build") / "Report"
    rules_file = catalog_records.report_template_dir(catalog_roots.catalog_root()) / "rules.yaml"
    rules = yaml.safe_load(rules_file.read_text())
    rules["verify"]["slow_seconds"] = 0.1
    rules_file.write_text(yaml.safe_dump(rules, sort_keys=False))
    _stub(tenant)
    result = _verify(tenant, built_report, full=True, parts=("visuals",))["visuals"]
    assert len(result["slow"]) == len(list(report_query.visual_queries(folder)))
    out = verify.summary({"model": "M", "measures": 1, "queries": 1, "visuals": result}, "d")["visuals"]
    assert out["slow"][0].endswith(" s") and "readers wait" in out["slow_means"]
    quiet = verify.summary({"model": "M", "measures": 1, "queries": 1, "visuals": {"ok": 1, "empty": [], "errors": []}}, "d")["visuals"]
    assert "slow" not in quiet
