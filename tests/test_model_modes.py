import json
import textwrap

import pytest
from pbip_test_support import published_tree

from spotultra.commands.shared.publish import loading
from spotultra.core import specyaml
from spotultra.core.model import edit, tmdl
from spotultra.core.model.editing import yaml_text
from spotultra.core.project import load
from spotultra.errors import SpecError

SQL_PROJECT = "name: Shop\nworkspace: W\nsource: {template: sql, params: {Server: srv, Database: db}}\n"
DELTA_PROJECT = "name: Shop\nworkspace: W\nsource: {template: adls-delta, params: {SourceUrl: 'https://acct.dfs.core.windows.net/lake/sales'}}\n"
BARE_PROJECT = "name: Shop\nworkspace: W\n"
PROFILE = [{"name": "dbo.Orders", "source": {"Name": "dbo.Orders", "Schema": "dbo", "Item": "Orders"}}]
PROFILED = [{**PROFILE[0], "columns": [{"name": "OrderID"}, {"name": "Customer"}]}]
SOURCES = {
    "sql": (SQL_PROJECT, "dbo.Orders", ["Server", "Database", "Source"], "Sql.Database(Server, Database)"),
    "delta": (DELTA_PROJECT, "Orders", ["SourceUrl", "Source"], "AzureStorage.DataLake(SourceUrl, [HierarchicalNavigation = true])"),
}
ON_EVERY_SOURCE = pytest.mark.parametrize("source", list(SOURCES))
PUBLISHED = """expressions:
  Published: 'AnalysisServices.Database("powerbi://api.powerbi.com/v1.0/myorg/Sales Workspace", "Sales Model")'
tables:
"""
ONELAKE = """
expressions:
  WorkspaceId: '"11111111-2222-3333-4444-555555555555" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]'
  LakehouseId: '"66666666-7777-8888-9999-000000000000" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]'
  OneLake: 'AzureStorage.DataLake("https://onelake.dfs.fabric.microsoft.com/" & WorkspaceId & "/" & LakehouseId, [HierarchicalNavigation = true])'
"""
PRODUCT = """
name: Shop
tables:
  Product:
    entity: DimProduct
{extra}    columns:
      Product Key: {{from: ProductID, type: int64}}
      Product: {{from: ProductName}}
      Color: string
"""


def _project(project_dir, model: str, project: str = SQL_PROJECT):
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


def _written(project_dir, model) -> tuple[dict[str, str], str, str]:
    definition = published_tree(tmdl.write(model, project_dir / "out"), project_dir / "tree") / "definition"
    names = [t.name for t in model.tables]
    tables = {n: (definition / "tables" / f"{f}.tmdl").read_text() for n, f in zip(names, tmdl.file_names(names), strict=True)}
    expressions = definition / "expressions.tmdl"
    return tables, expressions.read_text() if expressions.exists() else "", (definition / "database.tmdl").read_text()


@ON_EVERY_SOURCE
@pytest.mark.parametrize("expression", ["", "    expression: Source\n"])
def test_entity_table_reads_its_columns_through_the_project_source(project_dir, source, expression):
    project, _, injected, source_m = SOURCES[source]
    model, warnings = _built(project_dir, PRODUCT.format(extra="    schema: dbo\n" + expression), project)
    product = model.table("Product")
    assert [t.name for t in model.tables] == ["Product"] and warnings == []
    assert (product.entity, product.schema, product.expression, product.mode) == ("DimProduct", "dbo", "Source", "directLake")
    assert {c.name: c.source for c in product.columns} == {
        "Product Key": "ProductID",
        "Product": "ProductName",
        "Color": "Color",
    }
    assert list(model.expressions) == injected and model.expressions["Source"] == source_m
    tables, expressions, database = _written(project_dir, model)
    text = tables["Product"]
    block = (
        "\tpartition Product = entity\n\t\tmode: directLake\n\t\tsource\n\t\t\tentityName: DimProduct\n\t\t\tschemaName: dbo\n\t\t\texpressionSource: Source\n"
    )
    assert text.endswith(block + "\n")
    assert "\tcolumn 'Product Key'\n\t\tdataType: int64\n\t\tsummarizeBy: none\n\t\tsourceColumn: ProductID\n" in text
    assert "\tcolumn Product\n\t\tdataType: string\n\t\tsummarizeBy: none\n\t\tsourceColumn: ProductName\n" in text
    assert "\tcolumn Color\n\t\tdataType: string\n\t\tsummarizeBy: none\n\t\tsourceColumn: Color\n" in text
    assert f"expression Source = {source_m}\n" in expressions and database == "database\n\tcompatibilityLevel: 1604\n"


@ON_EVERY_SOURCE
def test_entity_table_reads_through_a_model_expression_without_the_project_source(project_dir, source):
    model, _ = _built(project_dir, PRODUCT.format(extra="    expression: OneLake\n").replace("name: Shop\n", "name: Shop" + ONELAKE, 1), SOURCES[source][0])
    product = model.table("Product")
    assert (product.expression, product.schema) == ("OneLake", None)
    assert list(model.expressions) == ["WorkspaceId", "LakehouseId", "OneLake"]
    tables, expressions, _ = _written(project_dir, model)
    assert tables["Product"].endswith("\t\tmode: directLake\n\t\tsource\n\t\t\tentityName: DimProduct\n\t\t\texpressionSource: OneLake\n\n")
    assert "expression OneLake = AzureStorage.DataLake(" in expressions and "expression Source" not in expressions


@ON_EVERY_SOURCE
def test_direct_query_entity_model_keeps_the_added_measures_table(project_dir, source):
    model_text = PRODUCT.format(extra="    expression: Published\n    mode: directQuery\n").replace("tables:\n", PUBLISHED, 1)
    model_text += 'measures:\n  - {name: Products, expr: "COUNTROWS(Product)"}\n'
    model, _ = _built(project_dir, model_text, SOURCES[source][0])
    assert [t.name for t in model.tables] == ["Product", "_Measures"] and model.table("Product").mode == "directQuery"
    assert next(m.name for m in model.table("_Measures").measures) == "Products"
    tables, _, database = _written(project_dir, model)
    assert "\tpartition Product = entity\n\t\tmode: directQuery\n" in tables["Product"] and "\t\tmode: import\n" in tables["_Measures"]
    assert database.endswith("compatibilityLevel: 1567\n")


M_TABLE = """
name: Shop
tables:
  Rates:
    m: '#table(type table [Rate = number], {{1}})'
{mode}    columns: {Rate: double}
"""


@pytest.mark.parametrize(("mode", "written"), [("", "import"), ("import", "import"), ("directQuery", "directQuery"), ("dual", "dual")])
def test_mode_on_an_m_table(project_dir, mode, written):
    model, _ = _built(project_dir, M_TABLE.replace("{mode}", f"    mode: {mode}\n" if mode else ""))
    assert model.table("Rates").mode == (mode or None) and model.table("Rates").entity is None
    tables, _, database = _written(project_dir, model)
    assert f"\tpartition Rates = m\n\t\tmode: {written}\n\t\tsource =\n" in tables["Rates"] and database.endswith("1567\n")


ORDERS = """
name: Shop
tables:
  Orders:
    source: {source}
{mode}    columns:
      Order ID: {{from: OrderID, type: int64}}
      Customer: {{}}
"""


@ON_EVERY_SOURCE
@pytest.mark.parametrize("mode", ["directQuery", "dual", "import"])
def test_mode_on_a_source_table_keeps_its_m(project_dir, source, mode):
    project, item = SOURCES[source][0], SOURCES[source][1]
    plain, _ = _built(project_dir, ORDERS.format(source=item, mode=""), project)
    model, warnings = _built(project_dir, ORDERS.format(source=item, mode=f"    mode: {mode}\n"), project)
    orders = model.table("Orders")
    assert orders.mode == mode and orders.m == plain.table("Orders").m and warnings == []
    assert list(model.expressions) == SOURCES[source][2]
    tables, _, _ = _written(project_dir, model)
    assert f"\tpartition Orders = m\n\t\tmode: {mode}\n\t\tsource =\n" in tables["Orders"]


LAKE = """
name: Shop
tables:
  Product:
    entity: DimProduct
    columns:
      Product: {from: ProductName}
      List Price: {from: ListPrice, type: decimal}
  Sales:
    entity: FactSales
    expression: Source
    columns: {Amount: decimal}
measures:
  - {name: Revenue, expr: "SUM(Sales[Amount])"}
  - {name: Products, expr: "COUNTROWS(Product)"}
"""


@ON_EVERY_SOURCE
def test_direct_lake_model_writes_measures_on_its_measures_table(project_dir, source):
    model, _ = _built(project_dir, LAKE + "measures_table: Sales\n", SOURCES[source][0])
    assert [t.name for t in model.tables] == ["Product", "Sales"]
    assert [m.name for m in model.table("Sales").measures if m.zero_for is None] == ["Revenue", "Products"]
    assert model.table("Product").measures == []
    tables, _, _ = _written(project_dir, model)
    assert "\tmeasure Revenue = SUM('Sales'[Amount])\n" in tables["Sales"] and "\tmeasure Products = COUNTROWS('Product')\n" in tables["Sales"]


@ON_EVERY_SOURCE
@pytest.mark.parametrize(
    ("tail", "expected"),
    [
        (
            "",
            "model.yaml:12:1: measures: in a model with a directLake table SpotUltra adds no measures table; "
            "set measures_table to the model's table that holds these measures",
        ),
        (
            "measures_table: _Measures\n",
            "model.yaml:15:1: measures_table: '_Measures' is not a table of the model; "
            "in a model with a directLake table the measures go on one of its own tables",
        ),
    ],
)
def test_direct_lake_model_needs_a_measures_table_of_its_own(project_dir, source, tail, expected):
    assert _errors(project_dir, LAKE + tail, SOURCES[source][0]) == [expected]


def test_measure_named_like_a_column_of_the_measures_table_is_located_at_the_measure(project_dir):
    model = LAKE.replace("name: Products", "name: List Price") + "measures_table: Product\n"
    lines = _errors(project_dir, model)
    assert len(lines) == 1 and lines[0].startswith("model.yaml:14:5: measure 'List Price' has the name of column Product[List Price]")


RULE = "name: Shop\ntables:\n  T:\n{table}"


@pytest.mark.parametrize(
    ("table", "project", "expected"),
    [
        (
            "    m: x\n    entity: E\n    columns: {A: string}\n",
            SQL_PROJECT,
            "model.yaml:3:3: table T: has `m`, `entity`; keep exactly one of `m`, `source`, `entity`, `dax`, `fields`",
        ),
        (
            "    source: Orders\n    entity: E\n    columns: {A: string}\n",
            DELTA_PROJECT,
            "model.yaml:3:3: table T: has `source`, `entity`; keep exactly one of `m`, `source`, `entity`, `dax`, `fields`",
        ),
        (
            "    columns: {A: string}\n",
            SQL_PROJECT,
            "model.yaml:3:3: table T: needs one of `m` (Power Query), `source` (a table from spotultra.yaml's source), "
            "`entity` (a table or view read through a model expression), `dax` (a calculated table from a DAX expression), "
            "`fields` (a field parameter over the model's columns and measures)",
        ),
        (
            "    m: x\n    mode: Import\n    columns: {A: string}\n",
            SQL_PROJECT,
            "model.yaml:5:5: table T: mode 'Import' is not a storage mode; use one of import, directQuery, dual, directLake",
        ),
        (
            "    entity: E\n    mode: directlake\n    columns: {A: string}\n",
            DELTA_PROJECT,
            "model.yaml:5:5: table T: mode 'directlake' is not a storage mode; use one of import, directQuery, dual, directLake",
        ),
        ("    m: x\n    mode: directLake\n    columns: {A: string}\n", SQL_PROJECT, "model.yaml:5:5: table T: `mode: directLake` needs `entity`"),
        ("    source: Orders\n    mode: directLake\n    columns: {A: string}\n", DELTA_PROJECT, "model.yaml:5:5: table T: `mode: directLake` needs `entity`"),
        (
            "    entity: E\n    mode: import\n    columns: {A: string}\n",
            SQL_PROJECT,
            "model.yaml:5:5: table T: a table with `entity` takes one of the modes directLake, directQuery; without `mode` it is directLake",
        ),
        (
            "    entity: E\n    mode: dual\n    columns: {A: string}\n",
            DELTA_PROJECT,
            "model.yaml:5:5: table T: a table with `entity` takes one of the modes directLake, directQuery; without `mode` it is directLake",
        ),
        ("    m: x\n    schema: dbo\n    columns: {A: string}\n", SQL_PROJECT, "model.yaml:5:5: table T: `schema` applies only to a table with `entity`"),
        (
            "    source: Orders\n    expression: Source\n    columns: {A: string}\n",
            DELTA_PROJECT,
            "model.yaml:5:5: table T: `expression` applies only to a table with `entity`",
        ),
        (
            "    entity: E\n    expression: Lakehouse\n    columns: {A: string}\n",
            SQL_PROJECT,
            "model.yaml:5:5: table T: expression 'Lakehouse' is not in model.yaml `expressions:`; "
            "name one of them, or leave out `expression` to read through Source, the project's source",
        ),
        (
            "    entity: E\n    columns: {A: string}\n",
            BARE_PROJECT,
            "model.yaml:3:3: table T: reads through Source, the project's source, but spotultra.yaml gives no usable `source`; "
            "add one, or define Source in model.yaml `expressions:`",
        ),
        (
            "    entity: E\n    columns: {}\n",
            SQL_PROJECT,
            "model.yaml:3:3: table T: a table with `entity` needs at least one column read from it, a column without `expr` or `labels:`",
        ),
        (
            "    entity: E\n    columns: {Total: {type: int64, expr: 'COUNTROWS(T)'}}\n",
            DELTA_PROJECT,
            "model.yaml:3:3: table T: a table with `entity` needs at least one column read from it, a column without `expr` or `labels:`",
        ),
        ("    entity: ''\n    columns: {A: string}\n", SQL_PROJECT, "model.yaml:4:5: table T: `entity` needs one name"),
        ("    entity: E\n    schema: {name: dbo}\n    columns: {A: string}\n", DELTA_PROJECT, "model.yaml:5:5: table T: `schema` needs one name"),
    ],
)
def test_table_rules_are_errors_located_at_the_key(project_dir, table, project, expected):
    assert _errors(project_dir, RULE.format(table=table), project) == [expected]


@pytest.mark.parametrize(
    ("column", "expected"),
    [
        ("A: {type: date, culture: en-GB}", "model.yaml:7:7: T[A]: only a table with `source` takes `culture`"),
        ("A: {type: datetime, strict: true}", "model.yaml:7:7: T[A]: only a table with `source` takes `strict`"),
        ("A: {m: '[B] + 1', type: int64}", "model.yaml:7:7: T[A]: only a table with `source` takes `m`"),
        ("A: {from: B, culture: fr-FR, strict: false}", "model.yaml:7:7: T[A]: only a table with `source` takes `culture`, `strict`"),
    ],
)
@pytest.mark.parametrize("project", [SQL_PROJECT, DELTA_PROJECT])
def test_source_only_column_keys_are_errors_in_an_entity_table(project_dir, column, expected, project):
    model = RULE.format(table=f"    entity: E\n    columns:\n      B: int64\n      {column}\n")
    assert _errors(project_dir, model, project) == [expected]


@ON_EVERY_SOURCE
def test_source_table_warns_once_for_strict_and_per_parsed_column(project_dir, source):
    model = f"""
    name: Shop
    tables:
      Orders:
        source: {SOURCES[source][1]}
        columns:
          Ordered: {{from: OrderDate, type: date, culture: en-GB, format: dd/MM/yyyy}}
          Shipped: {{from: ShippedAt, type: datetime, format: "yyyy-MM-dd HH:mm", strict: true}}
          Amount: {{from: Amount, type: decimal, format: "#,0.00", strict: false}}
          Late: {{m: '[Shipped] > [Ordered]', type: boolean, strict: true}}
      Rates:
        source: {SOURCES[source][1]}
        columns: {{Rate: double}}
    """
    _, warnings = _built(project_dir, model, SOURCES[source][0])
    assert warnings == [
        "table Orders: `strict` has no effect now, since a value that does not convert is an error in its cell; it is set on:\nShipped\nAmount\nLate",
        "Orders[Ordered]: the step that converts its text with `format` does not fold to the source; Power Query runs it after reading the column",
        "Orders[Shipped]: the step that converts its text with `format` does not fold to the source; Power Query runs it after reading the column",
    ]


def test_rename_in_an_entity_table_keeps_the_source_column():
    model = {"name": "Shop", "tables": {"Product": {"entity": "DimProduct", "columns": {"Color": "string", "Product": {"from": "ProductName"}}}}}
    out, changes = edit.apply(model, [{"rename_column": {"table": "Product", "from": "Color", "to": "Colour"}}])
    assert out["tables"]["Product"]["columns"] == {"Colour": {"from": "Color", "type": "string"}, "Product": {"from": "ProductName"}}
    assert changes == ["1 rename_column: Product[Color] -> Product[Colour]; from: Color keeps the source column"]


def test_put_table_takes_the_entity_keys_and_keeps_them_text():
    entry = {"name": "Product", "entity": "DimProduct", "schema": "dbo", "expression": "OneLake", "mode": "directQuery", "columns": {"Product": "string"}}
    out, _ = edit.apply({"name": "Shop", "tables": {}}, [{"put_table": entry}])
    assert out["tables"]["Product"] == {k: v for k, v in entry.items() if k != "name"}
    loaded = specyaml.load("model.yaml", "name: Shop\ntables:\n  '2024':\n    entity: 2024\n    schema: 1.10\n    columns: {A: string}\n")
    assert yaml_text.plain(loaded)["tables"]["2024"] == {"entity": "2024", "schema": "1.10", "columns": {"A": "string"}}
    assert "entity" in edit.FORMS["put_table"]


def test_renaming_the_measures_table_of_a_direct_lake_model_follows_it():
    model = {"name": "Shop", "measures_table": "Sales", "tables": {"Sales": {"entity": "FactSales", "columns": {"Amount": "decimal"}}}}
    model["measures"] = [{"name": "Revenue", "expr": "SUM(Sales[Amount])"}]
    out, _ = edit.apply(model, [{"rename_table": {"from": "Sales", "to": "Fact Sales"}}])
    assert out["measures_table"] == "Fact Sales" and list(out["tables"]) == ["Fact Sales"]
    assert out["measures"] == [{"name": "Revenue", "expr": "SUM('Fact Sales'[Amount])"}]


OWN_MEASURES = """
name: Shop
tables:
  Orders:
    source: {source}
{mode}    columns:
      Order ID: {{from: OrderID, type: int64}}
      Amount: decimal
  Figures:
    m: '#table(type table [Key = number], {{}})'
{mode}    hidden: true
    columns: {{Key: {{type: int64, hidden: true}}}}
measures:
  - {{name: Revenue, expr: "SUM(Orders[Amount])"}}
measures_table: {owner}
"""


@ON_EVERY_SOURCE
@pytest.mark.parametrize("mode", ["", "import", "directQuery", "dual"])
@pytest.mark.parametrize("owner", ["Figures", "Orders"])
def test_measures_table_naming_a_table_of_the_model_holds_the_measures_and_none_is_added(project_dir, source, mode, owner):
    text = OWN_MEASURES.format(source=SOURCES[source][1], mode=f"    mode: {mode}\n" if mode else "", owner=owner)
    model, _ = _built(project_dir, text, SOURCES[source][0])
    assert [t.name for t in model.tables] == ["Orders", "Figures"]
    assert [m.name for m in model.table(owner).measures if m.zero_for is None] == ["Revenue"]
    assert all(t.measures == [] for t in model.tables if t.name != owner)
    tables, _, _ = _written(project_dir, model)
    assert "\tmeasure Revenue = SUM('Orders'[Amount])\n" in tables[owner]


def test_measures_table_naming_no_table_of_the_model_is_the_table_spotultra_adds(project_dir):
    model, _ = _built(project_dir, OWN_MEASURES.format(source=SOURCES["sql"][1], mode="", owner="Totals"))
    assert [t.name for t in model.tables] == ["Orders", "Figures", "Totals"]
    assert [m.name for m in model.table("Totals").measures if m.zero_for is None] == ["Revenue"]


def test_a_model_table_with_the_default_measures_table_name_is_refused_with_both_choices(project_dir):
    text = OWN_MEASURES.format(source=SOURCES["sql"][1], mode="", owner="x").replace("Figures", "_Measures").replace("measures_table: x\n", "")
    assert _errors(project_dir, text) == [
        "model.yaml:12:1: measures: '_Measures', the measures table SpotUltra adds, is also a table of the model; "
        "set measures_table to '_Measures' to hold the measures on that table, or to another name for the table SpotUltra adds"
    ]


SOURCE_TYPED = """
name: Shop
tables:
  Orders:
    source: {source}
{mode}    columns:
      Order ID: {{from: OrderID, type: int64, source_type: true}}
      Customer: {{}}
      Amount: {{type: decimal, source_type: true}}
"""


@ON_EVERY_SOURCE
@pytest.mark.parametrize("mode", ["directQuery", "dual", "import"])
def test_a_source_type_column_has_no_change_type_step_and_keeps_its_declared_data_type(project_dir, source, mode):
    model, warnings = _built(project_dir, SOURCE_TYPED.format(source=SOURCES[source][1], mode=f"    mode: {mode}\n"), SOURCES[source][0])
    m = model.table("Orders").m
    typed = next(line for line in m.splitlines() if "Table.TransformColumnTypes" in line)
    assert '{"Customer", type text}' in typed and "Order ID" not in typed and "Amount" not in typed and warnings == []
    tables, _, _ = _written(project_dir, model)
    assert "\tcolumn 'Order ID'\n\t\tdataType: int64\n" in tables["Orders"] and "\tcolumn Amount\n\t\tdataType: decimal\n" in tables["Orders"]


def test_every_column_taking_the_source_type_leaves_no_change_type_step(project_dir):
    text = SOURCE_TYPED.format(source=SOURCES["sql"][1], mode="    mode: directQuery\n").replace("Customer: {}", "Customer: {source_type: true}")
    model, _ = _built(project_dir, text)
    assert "Table.TransformColumnTypes" not in model.table("Orders").m


@pytest.mark.parametrize(
    ("column", "message"),
    [
        ("{source_type: yes please}", "`source_type` takes only `true`"),
        ("{source_type: true, culture: en-GB}", "cannot be combined with `culture`"),
        ("{type: date, format: dd/MM/yyyy, source_type: true}", "cannot be combined with `culture`, a `format` that converts text"),
        ("{source_type: true, m: 'Text.Upper([Customer])'}", "cannot be combined with"),
    ],
)
def test_source_type_is_refused_where_the_cli_would_still_convert_the_column(project_dir, column, message):
    text = SOURCE_TYPED.format(source=SOURCES["sql"][1], mode="").replace("Customer: {}", f"Customer: {column}")
    errors = _errors(project_dir, text)
    assert any("Orders[Customer]" in e and message in e for e in errors), errors


def test_a_source_name_the_saved_profile_does_not_list_is_a_warning(project_dir, monkeypatch):
    monkeypatch.setitem(globals(), "PROFILE", PROFILED)
    _, warnings = _built(project_dir, ORDERS.format(source="dbo.Orders", mode=""))
    assert warnings == []
    _, warnings = _built(project_dir, ORDERS.format(source="dbo.Orders", mode="").replace("OrderID", "OrderId"))
    assert warnings == ["table Orders: the saved profile lists no source column OrderId"]
    _, warnings = _built(project_dir, ORDERS.format(source="Returns", mode=""), DELTA_PROJECT)
    assert warnings == ["table Orders: `source:` names a table the saved profile does not list"]
    project = _project(project_dir, ORDERS.format(source="Returns", mode=""), DELTA_PROJECT)
    saved = {"tables": PROFILED, "unreadable": [{"name": "Returns"}]}
    (project_dir / ".spotultra" / "discovery" / "profile.json").write_text(json.dumps(saved))
    assert loading.load_model(project)[1] == []
