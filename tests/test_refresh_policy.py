import pytest
from pbip_test_support import published_tree

from spotultra.core.model import declare, policy, tmdl
from spotultra.core.model.semantic import Column, Model, RefreshPolicy, Table

START = '#datetime(2000, 1, 1, 0, 0, 0) meta [IsParameterQuery = true, Type = "DateTime", IsParameterQueryRequired = true]'
END = '#datetime(2000, 1, 2, 0, 0, 0) meta [IsParameterQuery = true, Type = "DateTime", IsParameterQueryRequired = true]'
NAVIGATIONS = {
    "sql": 'Source{[Schema = "dbo", Item = "Orders"]}[Data]',
    "csv": 'let\n    File = Source{[Name = "Orders.csv"]}[Content]\nin\n    Table.PromoteHeaders(Csv.Document(File))',
    "excel": 'Source{[Name = "Orders", Kind = "Sheet"]}[Data]',
}
COLUMNS = [
    {"name": "Order ID", "from": "OrderID", "kind": "int64", "culture": "en-US", "format": None},
    {"name": "Ordered", "from": "Order Date", "kind": "datetime", "culture": "en-US", "format": None},
]
SOURCE_M = 'let\n    Source = Sql.Database("srv", "db")\nin\n    Source'


def _steps(m: str) -> list[str]:
    body = m.split("let\n", 1)[1].rsplit("\nin\n", 1)[0]
    return [line.strip().split(" = ", 1)[0] for line in body.split("\n") if line.startswith("    ") and not line.startswith("     ")]


@pytest.mark.parametrize("navigation", list(NAVIGATIONS))
def test_the_filter_follows_the_navigation_and_feeds_the_selection(navigation):
    m = declare.table_m(NAVIGATIONS[navigation], COLUMNS, None, "Order Date")
    assert _steps(m)[:3] == ["Raw", "Filtered", "Kept"]
    assert '    Filtered = Table.SelectRows(Raw, each [#"Order Date"] >= RangeStart and [#"Order Date"] < RangeEnd),\n' in m
    assert "    Kept = Table.SelectColumns(Filtered, " in m


@pytest.mark.parametrize("navigation", list(NAVIGATIONS))
def test_without_a_filter_the_steps_are_unchanged(navigation):
    assert declare.table_m(NAVIGATIONS[navigation], COLUMNS) == declare.table_m(NAVIGATIONS[navigation], COLUMNS, None, None)
    assert "Filtered" not in _steps(declare.table_m(NAVIGATIONS[navigation], COLUMNS))


def test_the_range_parameters_are_datetime_parameters():
    assert policy.expressions() == {"RangeStart": START, "RangeEnd": END}
    assert policy.names() == ("RangeStart", "RangeEnd")


@pytest.mark.parametrize(
    ("m", "found"),
    [
        ("each [d] >= RangeStart and [d] < RangeEnd", {"RangeStart", "RangeEnd"}),
        ("each [d] >= RangeStart", {"RangeStart"}),
        ("each [d] >= MyRangeStart and [d] < RangeEnds", set()),
        ("", set()),
    ],
)
def test_references_to_the_range_names_are_found_as_whole_names(m, found):
    assert policy.refers(m) == found


def _written(tmp_path, tables: list[Table]) -> tuple[dict[str, str], str]:
    root = published_tree(tmdl.write(Model("Shop", tables), tmp_path / "out"), tmp_path / "tree")
    files = dict(zip([t.name for t in tables], tmdl.file_names([t.name for t in tables]), strict=True))
    definition = root / "definition"
    return {n: (definition / "tables" / f"{f}.tmdl").read_text() for n, f in files.items()}, (definition / "database.tmdl").read_text()


@pytest.mark.parametrize(
    ("given", "block"),
    [
        (
            RefreshPolicy("year", 5, "day", 10),
            "\trefreshPolicy\n\t\tpolicyType: basic\n\t\tmode: import\n\t\trollingWindowGranularity: year\n\t\trollingWindowPeriods: 5\n"
            "\t\tincrementalGranularity: day\n\t\tincrementalPeriods: 10\n\t\tsourceExpression =\n",
        ),
        (
            RefreshPolicy("quarter", 8, "month", 2, -1),
            "\trefreshPolicy\n\t\tpolicyType: basic\n\t\tmode: import\n\t\trollingWindowGranularity: quarter\n\t\trollingWindowPeriods: 8\n"
            "\t\tincrementalGranularity: month\n\t\tincrementalPeriods: 2\n\t\tincrementalPeriodsOffset: -1\n\t\tsourceExpression =\n",
        ),
        (
            RefreshPolicy("year", 3, "day", 1, None, "List.Max(Source[ModifiedAt])", True),
            "\trefreshPolicy\n\t\tpolicyType: basic\n\t\tmode: hybrid\n\t\trollingWindowGranularity: year\n\t\trollingWindowPeriods: 3\n"
            "\t\tincrementalGranularity: day\n\t\tincrementalPeriods: 1\n\t\tpollingExpression = List.Max(Source[ModifiedAt])\n\t\tsourceExpression =\n",
        ),
    ],
)
def test_the_policy_is_written_beside_the_tables_one_import_partition(tmp_path, given, block):
    tables, _ = _written(tmp_path, [Table("Orders", SOURCE_M, [Column("Id", "int64")], policy=given)])
    written = tables["Orders"]
    assert block in written
    assert written.index("\tpartition Orders = m\n\t\tmode: import\n\t\tsource =\n") < written.index("\trefreshPolicy\n")
    assert written.count('Sql.Database("srv", "db")') == 2
    assert ("incrementalPeriodsOffset" in written) is (given.offset is not None)
    assert written.endswith("\t\t\t\t    Source\n\n")


def test_a_table_without_a_policy_is_written_as_before(tmp_path):
    tables, _ = _written(tmp_path, [Table("Orders", SOURCE_M, [Column("Id", "int64")])])
    assert "refreshPolicy" not in tables["Orders"]


@pytest.mark.parametrize(
    ("policies", "level"),
    [([None], 1567), ([RefreshPolicy("year", 5, "day", 10)], 1567), ([None, RefreshPolicy("year", 5, "day", 10, hybrid=True)], 1567)],
)
def test_the_compatibility_level_covers_the_policy(tmp_path, policies, level):
    tables = [Table(f"T{i}", SOURCE_M, [Column("Id", "int64")], policy=p) for i, p in enumerate(policies)]
    _, database = _written(tmp_path, tables)
    assert database == f"database\n\tcompatibilityLevel: {level}\n"


def test_the_policy_features_name_their_levels():
    model = Model(
        "Shop", [Table("A", SOURCE_M, policy=RefreshPolicy("year", 5, "day", 10)), Table("B", SOURCE_M, policy=RefreshPolicy("year", 5, "day", 1, hybrid=True))]
    )
    assert policy.features(model) == {"import_refresh_policy": True, "hybrid_refresh_policy": True}
    assert policy.features(Model("Shop", [Table("A", SOURCE_M)])) == {"import_refresh_policy": False, "hybrid_refresh_policy": False}
