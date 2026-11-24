import json
import textwrap

import pytest

from spotultra.commands.shared.publish import loading
from spotultra.core.model.semantic import RefreshPolicy
from spotultra.core.project import load
from spotultra.errors import SpecError

SQL_PROJECT = "name: Shop\nworkspace: W\nsource: {template: sql, params: {Server: srv, Database: db}}\n"
CSV_PROJECT = "name: Shop\nworkspace: W\nsource: {template: adls-csv, params: {SourceUrl: u}}\n"
EXCEL_PROJECT = "name: Shop\nworkspace: W\nsource: {template: excel-online, params: {Url: u}}\n"
PROFILE = [{"name": "dbo.Orders", "source": {"Name": "dbo.Orders", "Schema": "dbo", "Item": "Orders"}}]
NAVIGATIONS = {
    "sql": (SQL_PROJECT, "dbo.Orders", PROFILE),
    "csv": (CSV_PROJECT, "Orders", None),
    "excel": (EXCEL_PROJECT, "{Name: Orders, Kind: Sheet}", None),
}
ON_EVERY_NAVIGATION = pytest.mark.parametrize("navigation", list(NAVIGATIONS))
SOURCE_TABLE = """
name: Shop
tables:
  Orders:
    source: {source}
    refresh_policy: {policy}
    columns:
      Order ID: {{from: OrderID, type: int64}}
      Ordered: {{from: OrderDate, {ordered}}}
      Amount: {{from: Amount, type: decimal}}
"""
DATETIME = "type: datetime"
POLICY = "{rolling_window: {granularity: year, periods: 5}, incremental: {granularity: day, periods: 10}, filter: OrderDate}"
M_TABLE = """
name: Shop
tables:
  Orders:
    m: |
      let
          Source = Sql.Database("srv.example.net", "sales"),
          Rows = Source{{[Schema = "dbo", Item = "Orders"]}}[Data],
          Filtered = Table.SelectRows(Rows, each [OrderDate] >= {start} and [OrderDate] < {end})
      in
          Filtered
    refresh_policy: {policy}
    columns:
      OrderDate: {{type: datetime}}
"""
M_POLICY = "{rolling_window: {granularity: month, periods: 24}, incremental: {granularity: day, periods: 3}}"
WITHOUT_POLICY = "    refresh_policy: {policy}\n"


def _project(project_dir, model: str, project: str = SQL_PROJECT, profile: list[dict] | None = None):
    (project_dir / "spotultra.yaml").write_text(project)
    (project_dir / "model.yaml").write_text(textwrap.dedent(model))
    if profile is not None:
        folder = project_dir / ".spotultra" / "discovery"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "profile.json").write_text(json.dumps({"tables": profile}))
    return load(project_dir)


def _source_model(project_dir, navigation: str, policy: str = POLICY, ordered: str = DATETIME):
    project, source, profile = NAVIGATIONS[navigation]
    return loading.load_model(_project(project_dir, SOURCE_TABLE.format(source=source, policy=policy, ordered=ordered), project, profile))


def _m_model(project_dir, policy: str = M_POLICY, start: str = "RangeStart", end: str = "RangeEnd"):
    return loading.load_model(_project(project_dir, M_TABLE.format(policy=policy, start=start, end=end)))


def _errors(project_dir, model: str, project: str = SQL_PROJECT, profile: list[dict] | None = PROFILE) -> str:
    with pytest.raises(SpecError) as raised:
        loading.load_model(_project(project_dir, model, project, profile))
    return str(raised.value)


def _steps(m: str) -> list[str]:
    body = m.split("let\n", 1)[1].rsplit("\nin\n", 1)[0]
    return [line.strip().split(" = ", 1)[0] for line in body.split("\n") if line.startswith("    ") and not line.startswith("     ")]


@ON_EVERY_NAVIGATION
def test_a_source_tables_policy_filters_its_navigation_on_the_range(project_dir, navigation):
    built, _ = _source_model(project_dir, navigation)
    m = built.table("Orders").m
    assert _steps(m)[:3] == ["Raw", "Filtered", "Kept"]
    assert '    Filtered = Table.SelectRows(Raw, each [#"OrderDate"] >= RangeStart and [#"OrderDate"] < RangeEnd),\n' in m
    assert built.table("Orders").policy == RefreshPolicy("year", 5, "day", 10, None, None, False, "OrderDate")
    assert {"RangeStart", "RangeEnd"} <= set(built.expressions)


@ON_EVERY_NAVIGATION
def test_text_in_a_date_ordered_pattern_is_filtered_on_the_range_formatted_alike(project_dir, navigation):
    built, _ = _source_model(project_dir, navigation, ordered="type: datetime, format: yyyy-MM-dd HH:mm")
    m = built.table("Orders").m
    assert '[#"OrderDate"] >= DateTime.ToText(RangeStart, [Format = "yyyy-MM-dd HH:mm", Culture = "en-US"])' in m
    assert '[#"OrderDate"] < DateTime.ToText(RangeEnd, [Format = "yyyy-MM-dd HH:mm", Culture = "en-US"])' in m


@pytest.mark.parametrize(
    ("ordered", "filter_column", "reason"),
    [
        ("type: date", "OrderDate", "Microsoft documents the incremental-refresh filter only on a date/time column"),
        ("type: int64", "OrderDate", "is an integer with no declared date pattern"),
        ("type: datetime, format: dd/MM/yyyy", "OrderDate", "cannot be compared in date order"),
        (DATETIME, "ShippedDate", "No model column reads the filter column"),
    ],
)
def test_a_filter_column_the_range_cannot_bound_is_refused_with_the_options(project_dir, ordered, filter_column, reason):
    policy = POLICY.replace("filter: OrderDate", f"filter: {filter_column}")
    errors = _errors(project_dir, SOURCE_TABLE.format(source="dbo.Orders", policy=policy, ordered=ordered))
    assert "table Orders: `refresh_policy.filter`: " in errors and reason in errors, errors


def test_without_a_policy_nothing_changes(project_dir):
    model = SOURCE_TABLE.replace(WITHOUT_POLICY, "").format(source="dbo.Orders", ordered=DATETIME)
    built, warnings = loading.load_model(_project(project_dir, model, profile=PROFILE))
    assert "Filtered" not in _steps(built.table("Orders").m)
    assert not {"RangeStart", "RangeEnd"} & set(built.expressions)
    assert built.table("Orders").policy is None
    assert not any("refresh_policy" in w for w in warnings)


def test_an_m_table_keeps_its_own_filter(project_dir):
    built, warnings = _m_model(project_dir)
    assert "Filtered = Table.SelectRows(Rows, each [OrderDate] >= RangeStart and [OrderDate] < RangeEnd)" in built.table("Orders").m
    assert built.table("Orders").policy == RefreshPolicy("month", 24, "day", 3)
    assert {"RangeStart", "RangeEnd"} <= set(built.expressions)
    assert warnings == []


@pytest.mark.parametrize(("start", "end"), [("RangeStart", "#datetime(2024, 1, 1, 0, 0, 0)"), ("#datetime(2020, 1, 1, 0, 0, 0)", "RangeEnd")])
def test_an_m_table_that_does_not_filter_on_both_is_warned(project_dir, start, end):
    _, warnings = _m_model(project_dir, start=start, end=end)
    assert any(w.startswith("table Orders: its M does not refer to both of these") and w.endswith("RangeStart\nRangeEnd") for w in warnings), warnings


@pytest.mark.parametrize(
    ("policy", "message"),
    [
        (
            "{rolling_window: {granularity: year, periods: 5}, incremental: {granularity: day, periods: 10}}",
            "a `source:` table with `refresh_policy` needs `filter`",
        ),
        ("[year]", "`refresh_policy` is a mapping with `rolling_window`, `incremental`"),
        ("{incremental: {granularity: day, periods: 10}, filter: OrderDate}", "`refresh_policy.rolling_window` is a mapping with `granularity` and `periods`"),
        (
            "{rolling_window: {granularity: week, periods: 5}, incremental: {granularity: day, periods: 10}, filter: OrderDate}",
            "`refresh_policy.rolling_window.granularity` is one of:\nday\nmonth\nquarter\nyear",
        ),
        (
            "{rolling_window: {granularity: year, periods: 0}, incremental: {granularity: day, periods: 10}, filter: OrderDate}",
            "periods` is a whole number above zero",
        ),
        (
            "{rolling_window: {granularity: year, periods: true}, incremental: {granularity: day, periods: 10}, filter: OrderDate}",
            "periods` is a whole number above zero",
        ),
        (
            "{rolling_window: {granularity: year, periods: 5}, incremental: {granularity: day, periods: 1.5}, filter: OrderDate}",
            "periods` is a whole number above zero",
        ),
        (
            "{rolling_window: {granularity: year, periods: 5, offset: -1}, incremental: {granularity: day, periods: 10}, filter: OrderDate}",
            "unknown keys ['offset']",
        ),
        (
            "{rolling_window: {granularity: year, periods: 5}, incremental: {granularity: day, periods: 10, offset: x}, filter: OrderDate}",
            "offset` is a whole number of periods",
        ),
        (
            "{rolling_window: {granularity: year, periods: 5}, incremental: {granularity: day, periods: 10}, filter: OrderDate, hybrid: false}",
            "`refresh_policy.hybrid` is `true` or left out",
        ),
        (
            "{rolling_window: {granularity: year, periods: 5}, incremental: {granularity: day, periods: 10}, filter: OrderDate, polling: 3}",
            "`refresh_policy.polling` is M text",
        ),
        (
            "{rolling_window: {granularity: year, periods: 5}, incremental: {granularity: day, periods: 10}, filter: OrderDate, window: 2}",
            "unknown keys ['window']",
        ),
    ],
)
def test_a_source_tables_policy_is_checked(project_dir, policy, message):
    errors = _errors(project_dir, SOURCE_TABLE.format(source="dbo.Orders", policy=policy, ordered=DATETIME))
    assert message in errors and "table Orders" in errors, errors


@pytest.mark.parametrize(
    ("given", "written"),
    [
        (
            "{rolling_window: {granularity: quarter, periods: 8}, incremental: {granularity: month, periods: 2, offset: -1}}",
            RefreshPolicy("quarter", 8, "month", 2, -1),
        ),
        (
            "{rolling_window: {granularity: year, periods: 3}, incremental: {granularity: day, periods: 1}, polling: 'List.Max(R[At])', hybrid: true}",
            RefreshPolicy("year", 3, "day", 1, None, "List.Max(R[At])", True),
        ),
    ],
)
def test_an_offset_a_polling_expression_and_hybrid_are_read(project_dir, given, written):
    built, _ = _m_model(project_dir, policy=given)
    assert built.table("Orders").policy == written


def test_an_m_table_takes_no_filter(project_dir):
    with pytest.raises(SpecError) as raised:
        _m_model(project_dir, policy=M_POLICY[:-1] + ", filter: OrderDate}")
    assert "`refresh_policy.filter` is for a `source:` table" in str(raised.value)


def test_an_entity_table_takes_no_policy(project_dir):
    model = "name: Shop\ntables:\n  Product:\n    entity: DimProduct\n    refresh_policy: " + M_POLICY + "\n    columns:\n      Id: {type: int64}\n"
    errors = _errors(project_dir, model)
    assert "table Product: `refresh_policy` applies only to a table with" in errors, errors


def test_the_range_names_are_reserved_beside_a_policy(project_dir):
    model = M_TABLE.format(policy=M_POLICY, start="RangeStart", end="RangeEnd") + "expressions:\n  rangestart: '#datetime(2001, 1, 1, 0, 0, 0)'\n"
    assert "expression rangestart: the name is reserved for the refresh policy's range" in _errors(project_dir, model)


def test_a_source_parameter_of_a_range_name_is_refused_beside_a_policy(project_dir):
    project = (
        "name: Shop\nworkspace: W\nsource:\n  parameters: {RangeEnd: {type: DateTime}}\n  params: {RangeEnd: 2020-01-01T00:00}\n"
        '  source_m: Sql.Database("srv", "db")\n  list_m: Source\n  table_m: Source{[Name = "{{Name}}"]}[Data]\n'
    )
    errors = _errors(project_dir, SOURCE_TABLE.format(source="Orders", policy=POLICY, ordered=DATETIME), project, None)
    assert "spotultra.yaml parameter RangeEnd: the name is reserved for the refresh policy's range" in errors


@pytest.mark.parametrize(("place", "user"), [("table", "Orders"), ("expression", "Since")])
def test_the_range_names_without_a_policy_are_warned(project_dir, place, user):
    without = M_TABLE.replace(WITHOUT_POLICY, "")
    if place == "table":
        model = without.format(start="RangeStart", end="RangeEnd")
    else:
        model = without.format(start="Since", end="#datetime(2030, 1, 1, 0, 0, 0)") + "expressions:\n  Since: RangeStart\n"
    _, warnings = loading.load_model(_project(project_dir, model))
    assert any(w.startswith("no table has `refresh_policy`") and w.endswith(f"They are used by:\n{user}") for w in warnings), warnings


@ON_EVERY_NAVIGATION
@pytest.mark.parametrize(
    ("pattern", "start"),
    [
        ("yyyyMMdd", "Date.Year(RangeStart) * 10000 + Date.Month(RangeStart) * 100 + Date.Day(RangeStart)"),
        ("yyyyMM", "Date.Year(RangeStart) * 100 + Date.Month(RangeStart)"),
        ("yyyyMMddHH", "Date.Year(RangeStart) * 1000000 + Date.Month(RangeStart) * 10000 + Date.Day(RangeStart) * 100 + Time.Hour(RangeStart)"),
    ],
)
def test_an_integer_date_key_is_filtered_on_the_range_converted_to_its_pattern(project_dir, navigation, pattern, start):
    built, _ = _source_model(project_dir, navigation, ordered=f"type: int64, format: {pattern}")
    orders = built.table("Orders")
    end = start.replace("RangeStart", "RangeEnd")
    assert f'Filtered = Table.SelectRows(Raw, each [#"OrderDate"] >= {start} and [#"OrderDate"] < {end}),\n' in orders.m
    assert '{"Ordered", Int64.Type}' in orders.m and "DateTime.ToText" not in orders.m
    assert next(c for c in orders.columns if c.name == "Ordered").format is None


@pytest.mark.parametrize("pattern", ["ddMMyyyy", "yyyyMMddHHmmssfff", "yyMMdd"])
def test_an_integer_key_whose_pattern_does_not_run_from_the_year_down_is_refused(project_dir, pattern):
    errors = _errors(project_dir, SOURCE_TABLE.format(source="dbo.Orders", policy=POLICY, ordered=f"type: int64, format: {pattern}"))
    assert f"is an integer key in the pattern `{pattern}`" in errors and "leave the table without incremental refresh" in errors, errors


def test_an_integer_with_a_display_format_keeps_it_and_names_the_date_pattern_option(project_dir):
    errors = _errors(project_dir, SOURCE_TABLE.format(source="dbo.Orders", policy=POLICY, ordered="type: int64, format: '#,0'"))
    assert "is an integer with no declared date pattern" in errors and "declare its pattern as the column's `format`, for example yyyyMMdd" in errors
    plain = SOURCE_TABLE.replace(WITHOUT_POLICY, "").format(source="dbo.Orders", ordered="type: int64, format: '#,0'")
    built, _ = loading.load_model(_project(project_dir, plain, profile=PROFILE))
    assert next(c for c in built.table("Orders").columns if c.name == "Ordered").format == "#,0"
