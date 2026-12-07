import pytest
from pbip_test_support import published_tree

from spotultra.core.model import tmdl
from spotultra.core.model.parsing import table_spec
from spotultra.core.model.semantic import Column, Measure, Model, Relationship, Table

SOURCE = {"Source": 'let\n    Source = Sql.Database("srv.example.net", "wh_sales")\nin\n    Source'}
BASE = '#table(type table [a = Int64.Type, b = text], {{1,"x"},{2,"y"}})'


def _base() -> Table:
    return Table("T", BASE, [Column("a", "int64"), Column("b")], [Measure("Total A", "SUM(T[a])")])


def _parameter(table_name: str, fields: list) -> Table:
    return Table(table_name, "", table_spec.parameter_columns(table_name), fields=fields)


def _write(tmp_path, tables: list[Table]):
    root = published_tree(tmdl.write(Model("Calculated", tables), tmp_path / "out"), tmp_path / "tree")
    definition = root / "definition"
    files = dict(zip([t.name for t in tables], tmdl.file_names([t.name for t in tables]), strict=True))
    return {n: (definition / "tables" / f"{f}.tmdl").read_text() for n, f in files.items()}, (definition / "database.tmdl").read_text()


def test_dax_table_column_reads_its_source_or_its_bracketed_name(tmp_path):
    columns = [Column("Product", source="[Product New]"), Column("Quantity Sold", format="#,0", summarize="sum")]
    table = Table("Ranked", "", columns, dax='SELECTCOLUMNS(T, "Product New", T[b], "Quantity Sold", T[a])')
    tables, _ = _write(tmp_path, [_base(), table])
    text = tables["Ranked"]
    assert "\tcolumn Product\n\t\tsummarizeBy: none\n\t\tsourceColumn: [Product New]\n\n" in text
    assert "\tcolumn 'Quantity Sold'\n\t\tformatString: #,0\n\t\tsummarizeBy: sum\n\t\tsourceColumn: [Quantity Sold]\n\n" in text
    assert "dataType" not in text
    assert "isNameInferred" not in text


def test_dax_table_partition_matches_the_confirmed_form(tmp_path):
    tables, _ = _write(tmp_path, [_base(), Table("Series", "", [Column("Value")], dax="GENERATESERIES(1, 5, 1)")])
    assert tables["Series"] == (
        "table Series\n\n\tcolumn Value\n\t\tsummarizeBy: none\n\t\tsourceColumn: [Value]\n\n"
        "\tpartition Series = calculated\n\t\tmode: import\n\t\tsource = GENERATESERIES(1, 5, 1)\n\n"
    )


def test_multiline_dax_is_written_below_source(tmp_path):
    expression = '\nTOPN(\n    10,\n    SUMMARIZE(T, T[b], "Total", [Total A]),\n    [Total]\n)\n'
    tables, _ = _write(tmp_path, [_base(), Table("Top", "", [Column("Total")], dax=expression)])
    assert tables["Top"].endswith(
        "\tpartition Top = calculated\n\t\tmode: import\n\t\tsource =\n"
        '\t\t\t\tTOPN(\n\t\t\t\t    10,\n\t\t\t\t    SUMMARIZE(T, T[b], "Total", [Total A]),\n\t\t\t\t    [Total]\n\t\t\t\t)\n\n'
    )


def test_group_by_column_reads_the_table_column(tmp_path):
    summary = Table(
        "Summary",
        "",
        [Column("b", source="T[b]"), Column("Total", summarize="sum")],
        [Measure("Summary Total", "SUM(Summary[Total])")],
        dax='SUMMARIZECOLUMNS(T[b], "Total", SUM(T[a]))',
    )
    tables, _ = _write(tmp_path, [_base(), summary])
    assert tables["Summary"].splitlines() == [
        "table Summary",
        "",
        "\tmeasure 'Summary Total' = SUM(Summary[Total])",
        "",
        "\tcolumn b",
        "\t\tsummarizeBy: none",
        "\t\tsourceColumn: T[b]",
        "",
        "\tcolumn Total",
        "\t\tsummarizeBy: sum",
        "\t\tsourceColumn: [Total]",
        "",
        "\tpartition Summary = calculated",
        "\t\tmode: import",
        '\t\tsource = SUMMARIZECOLUMNS(T[b], "Total", SUM(T[a]))',
        "",
    ]


def test_dax_column_name_with_a_closing_bracket_is_escaped(tmp_path):
    tables, _ = _write(tmp_path, [_base(), Table("Odd", "", [Column("a]b")], dax='ROW("a]b", 1)')])
    assert "\t\tsourceColumn: [a]]b]\n" in tables["Odd"]


def test_dax_table_keeps_a_calculated_column_as_today(tmp_path):
    table = Table("Series", "", [Column("Value", "int64"), Column("Double", "int64", expr="Series[Value] * 2")], dax="GENERATESERIES(1, 5, 1)")
    tables, _ = _write(tmp_path, [_base(), table])
    assert "\tcolumn Double = Series[Value] * 2\n\t\tdataType: int64\n\t\tsummarizeBy: none\n\n" in tables["Series"]


def test_field_parameter_matches_the_confirmed_form_line_by_line(tmp_path):
    tables, level = _write(tmp_path, [_base(), _parameter("Pick", [("T[b]", "b"), ("[Total A]", "Total A")])])
    assert tables["Pick"].splitlines() == [
        "table Pick",
        "",
        "\tcolumn Pick",
        "\t\tsummarizeBy: none",
        "\t\tsourceColumn: [Value1]",
        "\t\tsortByColumn: 'Pick Order'",
        "",
        "\t\trelatedColumnDetails",
        "\t\t\tgroupByColumn: 'Pick Fields'",
        "",
        "\tcolumn 'Pick Fields'",
        "\t\tisHidden",
        "\t\tsummarizeBy: none",
        "\t\tsourceColumn: [Value2]",
        "\t\tsortByColumn: 'Pick Order'",
        "",
        "\t\textendedProperty ParameterMetadata =",
        "\t\t\t\t{",
        '\t\t\t\t  "version": 3,',
        '\t\t\t\t  "kind": 2',
        "\t\t\t\t}",
        "",
        "\tcolumn 'Pick Order'",
        "\t\tisHidden",
        "\t\tformatString: 0",
        "\t\tsummarizeBy: sum",
        "\t\tsourceColumn: [Value3]",
        "",
        "\tpartition Pick = calculated",
        "\t\tmode: import",
        "\t\tsource =",
        "\t\t\t\t{",
        "\t\t\t\t    (\"b\", NAMEOF('T'[b]), 0),",
        "\t\t\t\t    (\"Total A\", NAMEOF('T'[Total A]), 1)",
        "\t\t\t\t}",
        "",
    ]
    assert level == "database\n\tcompatibilityLevel: 1567\n"


@pytest.mark.parametrize(
    ("field", "label", "row"),
    [
        ("[Total Orders]", None, "(\"Total Orders\", NAMEOF('Measure Table'[Total Orders]), 0)"),
        ("[total orders]", "Orders", "(\"Orders\", NAMEOF('Measure Table'[total orders]), 0)"),
        ("Measure Table[Total Orders]", "Orders", "(\"Orders\", NAMEOF('Measure Table'[Total Orders]), 0)"),
        ("'Order Lines'[Unit Price]", 'Say "Price"', '("Say ""Price""", NAMEOF(\'Order Lines\'[Unit Price]), 0)'),
    ],
)
def test_field_reference_is_table_qualified_and_label_defaults_to_its_name(tmp_path, field, label, row):
    measures = Table("Measure Table", "#table(type table [x = text], {})", [Column("x", hidden=True)], [Measure("Total Orders", "1")])
    lines = Table("Order Lines", BASE, [Column("Unit Price", "decimal")])
    tables, _ = _write(tmp_path, [measures, lines, _parameter("Metric Selection", [(field, label)])])
    text = tables["Metric Selection"]
    assert f"\t\t\t\t{{\n\t\t\t\t    {row}\n\t\t\t\t}}\n" in text
    assert "\tcolumn 'Metric Selection'\n" in text
    assert "\t\tsortByColumn: 'Metric Selection Order'\n\n\t\trelatedColumnDetails\n\t\t\tgroupByColumn: 'Metric Selection Fields'\n" in text


def test_model_holds_import_dax_and_field_parameter_tables_together(tmp_path):
    series = Table("Series", "", [Column("Value")], dax="GENERATESERIES(1, 3, 1)")
    pick = _parameter("Pick", [("T[a]", "A"), ("[Total A]", None)])
    tables, level = _write(tmp_path, [_base(), series, pick])
    assert "\tpartition T = m\n\t\tmode: import\n\t\tsource =\n" in tables["T"]
    assert "\tcolumn a\n\t\tdataType: int64\n\t\tsummarizeBy: none\n\t\tsourceColumn: a\n" in tables["T"]
    assert tables["Series"].endswith("\tpartition Series = calculated\n\t\tmode: import\n\t\tsource = GENERATESERIES(1, 3, 1)\n\n")
    assert "\t\t\t\t    (\"A\", NAMEOF('T'[a]), 0),\n\t\t\t\t    (\"Total A\", NAMEOF('T'[Total A]), 1)\n" in tables["Pick"]
    assert "\tpartition Pick = calculated\n\t\tmode: import\n\t\tsource =\n" in tables["Pick"]
    assert level == "database\n\tcompatibilityLevel: 1567\n"


def test_model_without_dax_or_fields_is_written_as_before(tmp_path):
    sales = Table(
        "Sales",
        'let\n    Raw = Source{[Schema="dbo",Item="Sales"]}[Data]\nin\n    Raw',
        [
            Column("Id", "int64", hidden=True),
            Column("Amount", "decimal", format="#,0.00", folder="Money", summarize="sum", source="LineTotal", desc="Line total"),
            Column("Size Label", expr='IF(Sales[Amount] > 100, "Large", "Small")', sort_by="Id"),
        ],
        [Measure("Total Amount", "SUM(Sales[Amount])", format="#,0", folder="Money", desc="All sales")],
        desc="Order lines",
    )
    product = Table(
        "Product Line", "", [Column("Product Key", "int64", source="ProductID")], mode="directQuery", entity="DimProduct", schema="dbo", expression="Source"
    )
    model = Model("Golden", [sales, product], dict(SOURCE), [Relationship("Sales", "Id", "Product Line", "Product Key")])
    root = published_tree(tmdl.write(model, tmp_path / "out"), tmp_path / "tree")
    written = {p.relative_to(root).as_posix(): p.read_text().split("\n") for p in root.rglob("*") if p.is_file()}
    assert written == {
        "definition.pbism": ['{"version": "4.0", "settings": {}}', ""],
        "definition/database.tmdl": ["database", "\tcompatibilityLevel: 1567", ""],
        "definition/expressions.tmdl": [
            "expression Source =",
            "\t\tlet",
            '\t\t    Source = Sql.Database("srv.example.net", "wh_sales")',
            "\t\tin",
            "\t\t    Source",
            "\tlineageTag: Source",
            "",
        ],
        "definition/model.tmdl": [
            "model Model",
            "\tculture: en-US",
            "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
            "\tsourceQueryCulture: en-US",
            "\tdiscourageImplicitMeasures",
            "",
            "ref table Sales",
            "ref table 'Product Line'",
            "",
        ],
        "definition/relationships.tmdl": ["relationship r000", "\tfromColumn: Sales.Id", "\ttoColumn: 'Product Line'.'Product Key'", ""],
        "definition/tables/Product Line.tmdl": [
            "table 'Product Line'",
            "",
            "\tcolumn 'Product Key'",
            "\t\tdataType: int64",
            "\t\tsummarizeBy: none",
            "\t\tsourceColumn: ProductID",
            "",
            "\tpartition 'Product Line' = entity",
            "\t\tmode: directQuery",
            "\t\tsource",
            "\t\t\tentityName: DimProduct",
            "\t\t\tschemaName: dbo",
            "\t\t\texpressionSource: Source",
            "",
            "",
        ],
        "definition/tables/Sales.tmdl": [
            "/// Order lines",
            "table Sales",
            "",
            "\t/// All sales",
            "\tmeasure 'Total Amount' = SUM(Sales[Amount])",
            "\t\tformatString: #,0",
            "\t\tdisplayFolder: Money",
            "",
            "\tcolumn Id",
            "\t\tdataType: int64",
            "\t\tisHidden",
            "\t\tsummarizeBy: none",
            "\t\tsourceColumn: Id",
            "",
            "\t/// Line total",
            "\tcolumn Amount",
            "\t\tdataType: decimal",
            "\t\tformatString: #,0.00",
            "\t\tdisplayFolder: Money",
            "\t\tsummarizeBy: sum",
            "\t\tsourceColumn: LineTotal",
            "",
            '\tcolumn \'Size Label\' = IF(Sales[Amount] > 100, "Large", "Small")',
            "\t\tdataType: string",
            "\t\tsummarizeBy: none",
            "\t\tsortByColumn: Id",
            "",
            "\tpartition Sales = m",
            "\t\tmode: import",
            "\t\tsource =",
            "\t\t\t\tlet",
            '\t\t\t\t    Raw = Source{[Schema="dbo",Item="Sales"]}[Data]',
            "\t\t\t\tin",
            "\t\t\t\t    Raw",
            "",
            "",
        ],
    }
