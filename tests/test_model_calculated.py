import json
import textwrap

import pytest
from pbip_test_support import published_tree

from spotultra.commands.develop import check
from spotultra.commands.shared.publish import loading
from spotultra.core import specyaml
from spotultra.core.model import edit, tmdl
from spotultra.core.model.editing import yaml_text
from spotultra.core.project import load
from spotultra.core.report.fields import Fields
from spotultra.errors import SpecError

SQL_PROJECT = "name: Shop\nworkspace: W\nsource: {template: sql, params: {Server: srv, Database: db}}\n"
DELTA_PROJECT = "name: Shop\nworkspace: W\nsource: {template: adls-delta, params: {SourceUrl: 'https://acct.dfs.core.windows.net/lake/sales'}}\n"
PROFILE = [{"name": "dbo.Orders", "source": {"Name": "dbo.Orders", "Schema": "dbo", "Item": "Orders"}}]
SOURCES = {
    "sql": (SQL_PROJECT, "dbo.Orders", ["Server", "Database", "Source"]),
    "delta": (DELTA_PROJECT, "Orders", ["SourceUrl", "Source"]),
}
ON_EVERY_SOURCE = pytest.mark.parametrize("source", list(SOURCES))
PUBLISHED = """expressions:
  Published: 'AnalysisServices.Database("powerbi://api.powerbi.com/v1.0/myorg/Sales Workspace", "Sales Model")'
tables:
"""
BASE = """
name: Shop
tables:
  Orders:
    source: {item}
    columns:
      Order ID: {{from: OrderID, type: int64}}
      Customer: {{}}
      Amount: {{type: decimal}}
  Exchange Rates:
    m: '#table(type table [Rate = number], {{{{1}}}})'
    columns: {{Rate: double}}
{extra}measures:
  - {{name: Revenue, expr: "SUM(Orders[Amount])"}}
"""


def _project(project_dir, model: str, project: str):
    (project_dir / "spotultra.yaml").write_text(project)
    (project_dir / "model.yaml").write_text(textwrap.dedent(model).lstrip("\n"))
    folder = project_dir / ".spotultra" / "discovery"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "profile.json").write_text(json.dumps({"tables": PROFILE}))
    return load(project_dir)


def _built(project_dir, model: str, project: str = SQL_PROJECT):
    return loading.load_model(_project(project_dir, model, project))


def _errors(project_dir, model: str, project: str = SQL_PROJECT) -> list[str]:
    with pytest.raises(SpecError) as e:
        _built(project_dir, model, project)
    return str(e.value).splitlines()


def _written(project_dir, model) -> tuple[dict[str, str], str]:
    definition = published_tree(tmdl.write(model, project_dir / "out"), project_dir / "tree") / "definition"
    names = [t.name for t in model.tables]
    tables = {n: (definition / "tables" / f"{f}.tmdl").read_text() for n, f in zip(names, tmdl.file_names(names), strict=True)}
    return tables, (definition / "database.tmdl").read_text()


def _base(source: str, extra: str) -> str:
    return BASE.format(item=SOURCES[source][1], extra=textwrap.indent(textwrap.dedent(extra).lstrip("\n"), "  "))


SUMMARY = """
Summary:
  dax: 'SUMMARIZECOLUMNS(Orders[Customer], "Total", [Revenue], "Order Count", COUNTROWS(Orders))'
  columns:
    Customer: {from: "Orders[Customer]"}
    Revenue Total: {from: "[Total]", type: decimal, format: "#,0"}
    Order Count: int64
Top:
  dax: |
    TOPN(
        3,
        SUMMARIZECOLUMNS(Orders[Customer], "Total", [Revenue]),
        [Total]
    )
  columns:
    Customer: {from: "Orders[Customer]"}
    Total: decimal
"""


@ON_EVERY_SOURCE
def test_dax_table_columns_read_their_from_or_their_bracketed_name(project_dir, source):
    model, warnings = _built(project_dir, _base(source, SUMMARY), SOURCES[source][0])
    summary, top = model.table("Summary"), model.table("Top")
    assert [t.name for t in model.tables] == ["Orders", "Exchange Rates", "Summary", "Top", "_Measures"] and warnings == []
    assert summary.dax == "SUMMARIZECOLUMNS('Orders'[Customer], \"Total\", [Revenue], \"Order Count\", COUNTROWS('Orders'))"
    assert (summary.mode, summary.fields, summary.m, summary.entity) == ("import", None, None, None)
    assert {c.name: c.source for c in summary.columns} == {"Customer": "Orders[Customer]", "Revenue Total": "[Total]", "Order Count": None}
    assert {c.name: c.source for c in top.columns} == {"Customer": "Orders[Customer]", "Total": None}
    assert list(model.expressions) == SOURCES[source][2]
    tables, database = _written(project_dir, model)
    text = tables["Summary"]
    assert text.endswith(
        "\tpartition Summary = calculated\n\t\tmode: import\n"
        "\t\tsource = SUMMARIZECOLUMNS('Orders'[Customer], \"Total\", [Revenue], \"Order Count\", COUNTROWS('Orders'))\n\n"
    )
    assert "\tcolumn Customer\n\t\tsummarizeBy: none\n\t\tsourceColumn: Orders[Customer]\n\n" in text
    assert "\tcolumn 'Revenue Total'\n\t\tformatString: #,0\n\t\tsummarizeBy: none\n\t\tsourceColumn: [Total]\n\n" in text
    assert "\tcolumn 'Order Count'\n\t\tsummarizeBy: none\n\t\tsourceColumn: [Order Count]\n\n" in text
    assert "dataType" not in text
    assert tables["Top"].endswith(
        "\tpartition Top = calculated\n\t\tmode: import\n\t\tsource =\n"
        "\t\t\t\tTOPN(\n\t\t\t\t    3,\n\t\t\t\t    SUMMARIZECOLUMNS('Orders'[Customer], \"Total\", [Revenue]),\n\t\t\t\t    [Total]\n\t\t\t\t)\n\n"
    )
    assert "\tcolumn Total\n\t\tsummarizeBy: none\n\t\tsourceColumn: [Total]\n\n" in tables["Top"]
    assert "\tpartition Orders = m\n\t\tmode: import\n" in tables["Orders"] and database == "database\n\tcompatibilityLevel: 1567\n"


@ON_EVERY_SOURCE
def test_dax_table_keeps_labels_and_expr_columns_as_calculated_columns(project_dir, source):
    extra = """
    Series:
      dax: GENERATESERIES(1, 3, 1)
      columns:
        Value: int64
        Double: {type: int64, expr: "Series[Value] * 2"}
        Size: {from: Value, labels: {1: Small, 2: Medium}, else: Large}
    """
    model, _ = _built(project_dir, _base(source, extra), SOURCES[source][0])
    series = model.table("Series")
    assert {c.name: c.source for c in series.columns} == {"Value": None, "Double": None, "Size": None, "Size Sort": None}
    tables, _ = _written(project_dir, model)
    text = tables["Series"]
    assert "\tcolumn Value\n\t\tsummarizeBy: none\n\t\tsourceColumn: [Value]\n\n" in text
    assert "\tcolumn Double = 'Series'[Value] * 2\n\t\tdataType: int64\n\t\tsummarizeBy: none\n\n" in text
    assert "\tcolumn Size =" in text and "VAR k = 'Series'[Value]" in text and "\tcolumn 'Size Sort' =" in text


PICK = """
Pick:
  fields:
    - field: Orders[Customer]
      label: Buyer
    - field: "[Revenue]"
    - {field: "'Exchange Rates'[Rate]", label: Say "Rate"}
"""


@ON_EVERY_SOURCE
def test_field_parameter_names_a_column_and_a_measure_with_labels(project_dir, source):
    model, warnings = _built(project_dir, _base(source, PICK), SOURCES[source][0])
    pick = model.table("Pick")
    assert warnings == [] and (pick.mode, pick.dax) == ("import", None)
    assert [(c.name, c.type, c.hidden, c.format) for c in pick.columns] == [
        ("Pick", "string", False, None),
        ("Pick Fields", "string", True, None),
        ("Pick Order", "int64", True, "0"),
    ]
    assert pick.fields == [("Orders[Customer]", "Buyer"), ("[Revenue]", None), ("'Exchange Rates'[Rate]", 'Say "Rate"')]
    tables, database = _written(project_dir, model)
    text = tables["Pick"]
    assert text.endswith(
        "\tpartition Pick = calculated\n\t\tmode: import\n\t\tsource =\n\t\t\t\t{\n"
        "\t\t\t\t    (\"Buyer\", NAMEOF('Orders'[Customer]), 0),\n"
        "\t\t\t\t    (\"Revenue\", NAMEOF('_Measures'[Revenue]), 1),\n"
        '\t\t\t\t    ("Say ""Rate""", NAMEOF(\'Exchange Rates\'[Rate]), 2)\n'
        "\t\t\t\t}\n\n"
    )
    assert "\tcolumn Pick\n\t\tsummarizeBy: none\n\t\tsourceColumn: [Value1]\n\t\tsortByColumn: 'Pick Order'\n" in text
    assert "\tcolumn 'Pick Fields'\n\t\tisHidden\n\t\tsummarizeBy: none\n\t\tsourceColumn: [Value2]\n" in text
    assert "\tcolumn 'Pick Order'\n\t\tisHidden\n\t\tformatString: 0\n\t\tsummarizeBy: sum\n\t\tsourceColumn: [Value3]\n" in text
    assert text.count("\tcolumn ") == 3 and database.endswith("1567\n")


PICKED = """  - {name: Picked, expr: "SELECTEDVALUE(Pick[Pick])"}
  - {name: Picked Field, expr: "SELECTEDVALUE(Pick[Pick Fields])"}
"""


@ON_EVERY_SOURCE
def test_measure_on_the_field_parameter_columns_passes_check(project_dir, source):
    result = check.run(_project(project_dir, _base(source, PICK) + PICKED, SOURCES[source][0]), None)
    assert result["model"] == "Shop" and result["measures"] == 3
    assert not [w for w in result["warnings"] if "Pick" in w]


@ON_EVERY_SOURCE
def test_report_field_reference_resolves_the_field_parameter_display_column(project_dir, source):
    model, _ = _built(project_dir, _base(source, PICK), SOURCES[source][0])
    ref = Fields(model).ref("Pick[Pick]")
    assert (ref.kind, ref.entity, ref.prop, ref.type) == ("Column", "Pick", "Pick", "string")
    assert model.columns()[("Pick", "Pick")] is model.table("Pick").columns[0]


@ON_EVERY_SOURCE
@pytest.mark.parametrize(
    ("field", "written"),
    [
        ("Orders[Amount]", "'Orders'[Amount]"),
        ("orders[amount]", "'orders'[amount]"),
        ("'Orders'[Order ID]", "'Orders'[Order ID]"),
        ("Exchange Rates[Rate]", "'Exchange Rates'[Rate]"),
        ("[revenue]", "'_Measures'[revenue]"),
        ("_Measures[Revenue]", "'_Measures'[Revenue]"),
        ("Summary[Total]", "'Summary'[Total]"),
    ],
)
def test_field_is_a_column_or_a_measure_of_the_model(project_dir, source, field, written):
    extra = f'Summary:\n  dax: SUMMARIZECOLUMNS(Orders[Customer], "Total", [Revenue])\n  columns: {{Total: decimal}}\nPick:\n  fields: [{{field: "{field}"}}]\n'
    model, _ = _built(project_dir, _base(source, extra), SOURCES[source][0])
    tables, _ = _written(project_dir, model)
    assert f'\t\t\t\t    ("{field.rpartition("[")[2][:-1]}", NAMEOF({written}), 0)\n' in tables["Pick"]


@ON_EVERY_SOURCE
def test_model_mixes_m_source_entity_dax_and_fields_tables(project_dir, source):
    extra = """
    Product:
      entity: DimProduct
      expression: Published
      mode: directQuery
      columns:
        Product: {from: ProductName}
    Series:
      dax: GENERATESERIES(1, 3, 1)
      columns: {Value: int64}
    Pick:
      fields:
        - {field: "Product[Product]"}
        - {field: "Series[Value]", label: Step}
        - {field: "[Revenue]"}
    """
    model, warnings = _built(project_dir, _base(source, extra).replace("tables:\n", PUBLISHED, 1), SOURCES[source][0])
    assert warnings == []
    assert [(t.name, t.mode) for t in model.tables] == [
        ("Orders", None),
        ("Exchange Rates", None),
        ("Product", "directQuery"),
        ("Series", "import"),
        ("Pick", "import"),
        ("_Measures", None),
    ]
    assert list(model.expressions) == [*SOURCES[source][2], "Published"]
    tables, database = _written(project_dir, model)
    assert "\tpartition Orders = m\n\t\tmode: import\n\t\tsource =\n" in tables["Orders"]
    assert "\tpartition 'Exchange Rates' = m\n\t\tmode: import\n\t\tsource =\n" in tables["Exchange Rates"]
    assert "\tpartition Product = entity\n\t\tmode: directQuery\n\t\tsource\n\t\t\tentityName: DimProduct\n" in tables["Product"]
    assert tables["Series"].endswith("\tpartition Series = calculated\n\t\tmode: import\n\t\tsource = GENERATESERIES(1, 3, 1)\n\n")
    assert "(\"Product\", NAMEOF('Product'[Product]), 0),\n" in tables["Pick"] and "(\"Step\", NAMEOF('Series'[Value]), 1),\n" in tables["Pick"]
    assert "(\"Revenue\", NAMEOF('_Measures'[Revenue]), 2)\n" in tables["Pick"]
    assert "\tpartition _Measures = m\n\t\tmode: import\n" in tables["_Measures"] and database.endswith("1567\n")


@ON_EVERY_SOURCE
def test_model_of_only_dax_and_fields_tables_gets_the_import_measures_table(project_dir, source):
    model_text = """
    name: Shop
    tables:
      Series:
        dax: GENERATESERIES(1, 5, 1)
        columns: {Value: int64}
      Pick:
        fields:
          - {field: "Series[Value]"}
          - {field: "[Steps]", label: Count}
    measures:
      - {name: Steps, expr: "COUNTROWS(Series)"}
    """
    model, _ = _built(project_dir, model_text, SOURCES[source][0])
    assert [t.name for t in model.tables] == ["Series", "Pick", "_Measures"] and model.expressions == {}
    assert next(m.name for m in model.table("_Measures").measures) == "Steps"
    tables, _ = _written(project_dir, model)
    assert "\tpartition _Measures = m\n\t\tmode: import\n" in tables["_Measures"]
    assert "(\"Count\", NAMEOF('_Measures'[Steps]), 1)\n" in tables["Pick"]


RULE = """name: Shop
tables:
  B:
    m: x
    columns: {a: int64, b: string}
    measures:
      - {name: Total, expr: "SUM(B[a])"}
  T:
"""
FORMS = "`m`, `source`, `entity`, `dax`, `fields`"
SERIES = "    dax: GENERATESERIES(1, 3, 1)\n"


@pytest.mark.parametrize(
    ("table", "project", "expected"),
    [
        (SERIES + "    fields: [{field: '[Total]'}]\n", SQL_PROJECT, f"model.yaml:8:3: table T: has `dax`, `fields`; keep exactly one of {FORMS}"),
        ("    m: x\n" + SERIES + "    columns: {Value: int64}\n", DELTA_PROJECT, f"model.yaml:8:3: table T: has `m`, `dax`; keep exactly one of {FORMS}"),
        (
            "    source: Orders\n    fields: [{field: '[Total]'}]\n",
            SQL_PROJECT,
            f"model.yaml:8:3: table T: has `source`, `fields`; keep exactly one of {FORMS}",
        ),
        ("    entity: E\n    fields: [{field: '[Total]'}]\n", DELTA_PROJECT, f"model.yaml:8:3: table T: has `entity`, `fields`; keep exactly one of {FORMS}"),
        (
            "    columns: {A: string}\n",
            SQL_PROJECT,
            "model.yaml:8:3: table T: needs one of `m` (Power Query), `source` (a table from spotultra.yaml's source), "
            "`entity` (a table or view read through a model expression), `dax` (a calculated table from a DAX expression), "
            "`fields` (a field parameter over the model's columns and measures)",
        ),
        (
            SERIES + "    mode: import\n    columns: {Value: int64}\n",
            SQL_PROJECT,
            "model.yaml:10:5: table T: a table with `dax` takes no `mode`; a calculated table is always import",
        ),
        (
            SERIES + "    mode: directLake\n    columns: {Value: int64}\n",
            DELTA_PROJECT,
            "model.yaml:10:5: table T: a table with `dax` takes no `mode`; a calculated table is always import",
        ),
        (
            "    fields: [{field: '[Total]'}]\n    mode: directQuery\n",
            SQL_PROJECT,
            "model.yaml:10:5: table T: a table with `fields` takes no `mode`; a calculated table is always import",
        ),
        (
            "    fields: [{field: '[Total]'}]\n    mode: Import\n",
            DELTA_PROJECT,
            "model.yaml:10:5: table T: a table with `fields` takes no `mode`; a calculated table is always import",
        ),
        (
            "    fields:\n      - {field: 'B[a]'}\n      - {field: 'B[zz]'}\n",
            SQL_PROJECT,
            "model.yaml:11:9: table T: field 'B[zz]' is not a column or measure of the model; name a column as Table[Column] or a measure as [Measure]",
        ),
        (
            "    fields:\n      - field: '[Nope]'\n        label: N\n",
            DELTA_PROJECT,
            "model.yaml:10:9: table T: field '[Nope]' is not a column or measure of the model; name a column as Table[Column] or a measure as [Measure]",
        ),
        (
            "    fields: [{field: 'X[a]'}]\n",
            SQL_PROJECT,
            "model.yaml:9:14: table T: field 'X[a]' is not a column or measure of the model; name a column as Table[Column] or a measure as [Measure]",
        ),
        (
            "    fields: [{field: '[a]'}]\n",
            DELTA_PROJECT,
            "model.yaml:9:14: table T: field '[a]' is not a column or measure of the model; name a column as Table[Column] or a measure as [Measure]",
        ),
        (
            "    fields: [{field: 'SUM(B[a])'}]\n",
            SQL_PROJECT,
            "model.yaml:9:14: table T: field 'SUM(B[a])' is not a column or measure of the model; name a column as Table[Column] or a measure as [Measure]",
        ),
        (
            "    fields: [{field: 'B[a] B[b]'}]\n",
            DELTA_PROJECT,
            "model.yaml:9:14: table T: field 'B[a] B[b]' is not a column or measure of the model; name a column as Table[Column] or a measure as [Measure]",
        ),
        (
            SERIES + "    columns: {}\n",
            SQL_PROJECT,
            "model.yaml:8:3: table T: a table with `dax` needs at least one column read from it, a column without `expr` or `labels:`",
        ),
        (
            SERIES,
            DELTA_PROJECT,
            "model.yaml:8:3: table T: a table with `dax` needs at least one column read from it, a column without `expr` or `labels:`",
        ),
        (
            SERIES + "    columns: {Twice: {type: int64, expr: 'COUNTROWS(T) * 2'}}\n",
            SQL_PROJECT,
            "model.yaml:8:3: table T: a table with `dax` needs at least one column read from it, a column without `expr` or `labels:`",
        ),
        ("    fields: [{field: '[Total]'}]\n    columns: {A: string}\n", DELTA_PROJECT, "model.yaml:10:5: table T: a table with `fields` takes no `columns`"),
        ("    dax: ''\n    columns: {A: string}\n", SQL_PROJECT, "model.yaml:9:5: table T: `dax` needs one DAX expression that returns a table"),
        ("    dax: [ROW]\n    columns: {A: string}\n", DELTA_PROJECT, "model.yaml:9:5: table T: `dax` needs one DAX expression that returns a table"),
        (
            '    dax: ROW("A, 1)\n    columns: {A: string}\n',
            SQL_PROJECT,
            'model.yaml:9:5: table T: `dax`: unterminated " in DAX starting at character 5: "A, 1)',
        ),
        (
            "    fields: []\n",
            DELTA_PROJECT,
            "model.yaml:9:5: table T: `fields` is a list of entries, each a mapping with `field` and an optional `label`",
        ),
        (
            "    fields: {field: '[Total]'}\n",
            SQL_PROJECT,
            "model.yaml:9:5: table T: `fields` is a list of entries, each a mapping with `field` and an optional `label`",
        ),
        ("    fields:\n      - field: [Total]\n", DELTA_PROJECT, "model.yaml:10:9: " + "{entry}"),
        ("    fields:\n      - {field: '[Total]'}\n      - {label: Total}\n", SQL_PROJECT, "model.yaml:11:9: " + "{entry}"),
        ("    fields:\n      - {field: '[Total]', name: Total}\n", DELTA_PROJECT, "model.yaml:10:9: " + "{entry}"),
        ("    fields:\n      - {field: '[Total]', label: ''}\n", SQL_PROJECT, "model.yaml:10:9: " + "{entry}"),
        ("    fields:\n      - '[Total]'\n", DELTA_PROJECT, "model.yaml:10:9: " + "{entry}"),
        (SERIES + "    schema: dbo\n    columns: {Value: int64}\n", SQL_PROJECT, "model.yaml:10:5: table T: `schema` applies only to a table with `entity`"),
    ],
)
def test_calculated_table_rules_are_errors_located_at_the_key(project_dir, table, project, expected):
    entry = (
        "table T: each entry of `fields` is a mapping with `field`, a column as Table[Column] or a measure as [Measure], "
        "and an optional `label`, both text; quote a value that starts with `[`, since YAML reads it as a list"
    )
    assert _errors(project_dir, RULE + table, project) == [expected.replace("{entry}", entry)]


@pytest.mark.parametrize(
    ("column", "expected"),
    [
        ("A: {type: date, culture: en-GB}", "model.yaml:12:7: T[A]: only a table with `source` takes `culture`"),
        ("A: {type: datetime, strict: true}", "model.yaml:12:7: T[A]: only a table with `source` takes `strict`"),
        ("A: {m: '[Value] + 1', type: int64}", "model.yaml:12:7: T[A]: only a table with `source` takes `m`"),
    ],
)
@pytest.mark.parametrize("project", [SQL_PROJECT, DELTA_PROJECT])
def test_source_only_column_keys_are_errors_in_a_dax_table(project_dir, column, expected, project):
    model = RULE + SERIES + f"    columns:\n      Value: int64\n      {column}\n"
    assert _errors(project_dir, model, project) == [expected]


@pytest.mark.parametrize("project", [SQL_PROJECT, DELTA_PROJECT])
def test_from_on_an_m_table_names_the_tables_that_take_it(project_dir, project):
    model = RULE.replace("columns: {a: int64, b: string}", "columns: {a: int64, b: {from: a}}") + SERIES + "    columns: {Value: int64}\n"
    assert _errors(project_dir, model, project) == [
        "model.yaml:5:25: B[b]: only a table with `source` or `entity` or `dax`, or a column with `labels:`, takes `from`"
    ]


CALCULATED = {
    "name": "Shop",
    "tables": {
        "Order Lines": {
            "m": "x",
            "columns": {"Amount": "decimal", "Customer": "string"},
            "measures": [{"name": "Revenue", "expr": "SUM('Order Lines'[Amount])"}],
        },
        "Summary": {
            "dax": "SUMMARIZECOLUMNS('Order Lines'[Customer], \"Total\", [Revenue])",
            "columns": {"Customer": {"from": "'Order Lines'[Customer]"}, "Total": {"from": "[Total]"}, "Label": {"from": "Customer", "labels": {"A": "Alpha"}}},
        },
        "Pick": {"fields": [{"field": "'Order Lines'[Customer]", "label": "Buyer"}, {"field": "[Revenue]"}]},
    },
}


def test_renaming_a_column_renames_it_in_dax_text_dax_column_sources_and_fields():
    out, changes = edit.apply(CALCULATED, [{"rename_column": {"table": "Order Lines", "from": "Customer", "to": "Buyer"}}])
    assert out["tables"]["Summary"]["dax"] == "SUMMARIZECOLUMNS('Order Lines'[Buyer], \"Total\", [Revenue])"
    assert out["tables"]["Summary"]["columns"] == {
        "Customer": {"from": "'Order Lines'[Buyer]"},
        "Total": {"from": "[Total]"},
        "Label": {"from": "Customer", "labels": {"A": "Alpha"}},
    }
    assert out["tables"]["Pick"]["fields"] == [{"field": "'Order Lines'[Buyer]", "label": "Buyer"}, {"field": "[Revenue]"}]
    assert changes == ["1 rename_column: Order Lines[Customer] -> Order Lines[Buyer] (expressions: 3); the table's M renames the column"]


def test_renaming_a_table_renames_it_in_dax_text_dax_column_sources_and_fields():
    out, changes = edit.apply(CALCULATED, [{"rename_table": {"from": "Order Lines", "to": "Lines"}}])
    assert out["tables"]["Summary"]["dax"] == "SUMMARIZECOLUMNS('Lines'[Customer], \"Total\", [Revenue])"
    assert out["tables"]["Summary"]["columns"]["Customer"] == {"from": "'Lines'[Customer]"}
    assert out["tables"]["Pick"]["fields"] == [{"field": "'Lines'[Customer]", "label": "Buyer"}, {"field": "[Revenue]"}]
    assert changes == ["1 rename_table: Order Lines -> Lines (expressions: 4)"]


def test_renaming_a_dax_table_column_keeps_its_bracketed_source():
    model = {"name": "Shop", "tables": {"Series": {"dax": "GENERATESERIES(1, 3, 1)", "columns": {"Value": "int64", "Twice": {"expr": "Series[Value] * 2"}}}}}
    out, changes = edit.apply(model, [{"rename_column": {"table": "Series", "from": "Value", "to": "Step"}}])
    assert out["tables"]["Series"]["columns"] == {"Step": {"from": "[Value]", "type": "int64"}, "Twice": {"expr": "Series[Step] * 2"}}
    assert changes == ["1 rename_column: Series[Value] -> Series[Step] (expressions: 1); from: [Value] keeps the source column"]


def test_renaming_the_dax_table_column_named_by_from_leaves_the_dax_output_name():
    out, _ = edit.apply(CALCULATED, [{"rename_column": {"table": "Summary", "from": "Total", "to": "Sum"}}])
    assert out["tables"]["Summary"]["columns"]["Sum"] == {"from": "[Total]"} and out["tables"]["Pick"] == CALCULATED["tables"]["Pick"]


def test_put_table_takes_dax_and_fields_and_keeps_them_text():
    series = {"name": "Series", "dax": "GENERATESERIES(1, 3, 1)", "columns": {"Value": "int64"}}
    pick = {"name": "Pick", "fields": [{"field": "Series[Value]", "label": "Step"}]}
    out, changes = edit.apply({"name": "Shop", "tables": {}}, [{"put_table": series}, {"put_table": pick}])
    assert out["tables"] == {"Series": {k: v for k, v in series.items() if k != "name"}, "Pick": {k: v for k, v in pick.items() if k != "name"}}
    assert changes == ["1 put_table: Series: added", "2 put_table: Pick: added"]
    loaded = specyaml.load("model.yaml", "name: Shop\ntables:\n  P:\n    fields:\n      - {field: 2024, label: 1.10}\n  S:\n    dax: 2024\n")
    assert yaml_text.plain(loaded)["tables"] == {"P": {"fields": [{"field": "2024", "label": "1.10"}]}, "S": {"dax": "2024"}}
    assert "dax" in edit.FORMS["put_table"] and "fields" in edit.FORMS["put_table"]


@ON_EVERY_SOURCE
def test_check_resolves_the_references_in_a_dax_table_at_its_key(project_dir, source):
    assert check.run(_project(project_dir, _base(source, SUMMARY), SOURCES[source][0]), None)["model"] == "Shop"
    wrong = """
    Wrong:
      dax: 'SUMMARIZECOLUMNS(Orders[Missing], Ledger[Customer], "Total", [Revenue], "Odd", [Nowhere])'
      columns:
        Customer: {from: "Ledger[Customer]"}
        Total: decimal
    """
    with pytest.raises(SpecError) as e:
        check.run(_project(project_dir, _base(source, wrong), SOURCES[source][0]), None)
    line = next(i for i, text in enumerate((project_dir / "model.yaml").read_text().splitlines(), 1) if "dax: 'SUMMARIZECOLUMNS(Orders[Missing]" in text)
    assert str(e.value).splitlines() == [
        f"model.yaml:{line}:5: table 'Wrong': unknown column Orders[Missing]",
        f"model.yaml:{line}:5: table 'Wrong': unknown table 'Ledger' in Ledger[Customer]",
    ]
