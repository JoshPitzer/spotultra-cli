import json
import textwrap

import pytest

from spotultra import config
from spotultra.commands.shared.publish import loading
from spotultra.core.project import load
from spotultra.errors import SpecError

SQL_PROJECT = "name: Shop\nworkspace: W\nsource: {template: sql, params: {Server: srv, Database: db}}\n"
DELTA_PROJECT = "name: Shop\nworkspace: W\nsource: {template: adls-delta, params: {SourceUrl: 'https://acct.dfs.core.windows.net/lake/sales'}}\n"
BARE_PROJECT = "name: Shop\nworkspace: W\n"
ONELAKE = """
expressions:
  OneLake: 'AzureStorage.DataLake("https://onelake.dfs.fabric.microsoft.com/" & "w" & "/" & "l", [HierarchicalNavigation = true])'
  Warehouse: 'Sql.Database("endpoint.example", "wh")'
  Other: 'Sql.Database("endpoint.example", "lh")'
  Copy: 'Sql.Database("endpoint.example", "wh")'
  Through: 'Warehouse'
  Published: 'AnalysisServices.Database("powerbi://api.powerbi.com/v1.0/myorg/Sales Workspace", "Sales Model")'
"""
BASE = """
name: Shop
{expressions}tables:
  Product:
    entity: DimProduct
    expression: {lake}
    columns:
      Product Key: {{from: ProductKey, type: int64}}
      Color: string
{extra}measures_table: Product
measures:
  - {{name: Products, expr: "COUNTROWS(Product)"}}
"""
IMPORTED = "  Extra:\n    m: '#table(type table [A = Int64.Type], {{1}})'\n    columns: {A: int64}\n"
CALENDAR = "  Calendar:\n    dax: 'CALENDAR(DATE(2024, 1, 1), DATE(2024, 12, 31))'\n    columns: {Date: {from: '[Date]', type: datetime}}\n"
COLORS = "  Colors:\n    dax: 'DISTINCT(SELECTCOLUMNS(Product, \"Shade\", Product[Color]))'\n    columns: {Shade: {from: '[Shade]'}}\n"
PICK = "  Pick:\n    fields: [{field: 'Product[Color]'}, {field: 'Product[Product Key]'}]\n"


def _entity(name: str, expression: str) -> str:
    return f"  {name}:\n    entity: {name}\n    expression: {expression}\n    columns: {{Key: int64}}\n"


def _model(lake: str = "Warehouse", extra: str = "") -> str:
    return BASE.format(expressions=ONELAKE, lake=lake, extra=extra)


def _project(project_dir, model: str, project: str):
    (project_dir / "spotultra.yaml").write_text(project)
    (project_dir / "model.yaml").write_text(textwrap.dedent(model).lstrip("\n"))
    folder = project_dir / ".spotultra" / "discovery"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "profile.json").write_text(json.dumps({"tables": []}))
    return load(project_dir)


def _built(project_dir, model: str, project: str = BARE_PROJECT):
    return loading.load_model(_project(project_dir, model, project))


def _errors(project_dir, model: str, project: str = BARE_PROJECT) -> str:
    with pytest.raises(SpecError) as e:
        _built(project_dir, model, project)
    return str(e.value)


def _texts() -> dict:
    return config.data("messages", "core", "model.yaml")["model"]


@pytest.mark.parametrize("mode", ["", "    mode: directQuery\n", "    mode: dual\n"])
def test_direct_lake_on_a_sql_endpoint_refuses_every_other_storage_mode(project_dir, mode):
    shown = {"": "import", "    mode: directQuery\n": "directQuery", "    mode: dual\n": "dual"}[mode]
    extra = IMPORTED.replace("    columns:", mode + "    columns:")
    assert _texts()["lake_mixed"].format(table="Extra", mode=shown, lake="Product") in _errors(project_dir, _model(extra=extra))


def test_direct_lake_on_a_sql_endpoint_refuses_direct_lake_on_onelake(project_dir):
    shown = _texts()["lake_flavours"]["onelake"]
    expected = _texts()["lake_mixed"].format(table="Customers", mode=shown, lake="Product")
    assert expected in _errors(project_dir, _model(extra=_entity("Customers", "OneLake")))


def test_direct_lake_on_a_sql_endpoint_refuses_a_second_source(project_dir):
    expected = _texts()["lake_source"].format(table="Lakehouse", lake="Product", expression="Other")
    assert expected in _errors(project_dir, _model(extra=_entity("Lakehouse", "Other")))


@pytest.mark.parametrize("expression", ["Warehouse", "Copy", "Through"])
def test_direct_lake_tables_over_one_sql_source_are_accepted(project_dir, expression):
    model, warnings = _built(project_dir, _model(extra=_entity("Sales", expression)))
    assert {t.name for t in model.tables} == {"Product", "Sales"} and warnings == []


@pytest.mark.parametrize("project", [SQL_PROJECT, DELTA_PROJECT])
def test_the_project_source_decides_which_direct_lake_the_default_expression_is(project_dir, project):
    model = BASE.format(expressions="", lake="Source", extra=IMPORTED)
    if project == SQL_PROJECT:
        assert _texts()["lake_mixed"].format(table="Extra", mode="import", lake="Product") in _errors(project_dir, model, project)
    else:
        assert {t.name for t in _built(project_dir, model, project)[0].tables} == {"Product", "Extra"}


@pytest.mark.parametrize("extra", [CALENDAR, PICK])
def test_a_calculated_table_that_reads_no_direct_lake_table_and_a_field_parameter_are_accepted_on_a_sql_endpoint(project_dir, extra):
    model, warnings = _built(project_dir, _model(extra=extra))
    assert len(model.tables) == 2 and warnings == []


def test_a_calculated_table_that_reads_a_direct_lake_table_is_refused_on_a_sql_endpoint(project_dir):
    expected = _texts()["lake_calculated"].format(table="Colors", tables="Product")
    assert expected in _errors(project_dir, _model(extra=COLORS))


@pytest.mark.parametrize("mode", ["", "    mode: directQuery\n"])
def test_direct_lake_on_onelake_takes_import_and_directquery_tables(project_dir, mode):
    extra = IMPORTED.replace("    columns:", mode + "    columns:") + CALENDAR + PICK
    model, warnings = _built(project_dir, _model("OneLake", extra))
    assert {t.name for t in model.tables} == {"Product", "Extra", "Calendar", "Pick"} and warnings == []


def test_a_calculated_table_that_reads_a_direct_lake_on_onelake_table_is_warned_about(project_dir):
    _, warnings = _built(project_dir, _model("OneLake", COLORS))
    assert warnings == [_texts()["lake_calculated_warned"].format(table="Colors", tables="Product")]


def _queried(expression: str) -> str:
    return f"""
name: Shop
{ONELAKE}tables:
  Product:
    entity: DimProduct
    expression: {expression}
    mode: directQuery
    columns:
      Product Key: {{from: ProductKey, type: int64}}
measures:
  - {{name: Products, expr: "COUNTROWS(Product)"}}
"""


@pytest.mark.parametrize(("expression", "function"), [("Warehouse", "Sql.Database"), ("Through", "Sql.Database")])
def test_a_directquery_entity_table_over_a_refused_source_is_refused(project_dir, expression, function):
    expected = _texts()["entity_direct_query"].format(table="Product", function=function, expression=expression)
    assert expected in _errors(project_dir, _queried(expression))


def test_a_directquery_entity_table_over_the_project_sql_source_is_refused(project_dir):
    model = _queried("Source").replace(ONELAKE, "")
    expected = _texts()["entity_direct_query"].format(table="Product", function="Sql.Database", expression="Source")
    assert expected in _errors(project_dir, model, SQL_PROJECT)


def test_a_directquery_entity_table_over_a_published_semantic_model_is_accepted(project_dir):
    model, warnings = _built(project_dir, _queried("Published"))
    assert model.table("Product").mode == "directQuery" and warnings == []


LAKE_COLUMNS = """
name: Shop
{expressions}tables:
  Product:
    entity: DimProduct
    expression: {lake}
{mode}    columns:
      Product Key: {{from: ProductKey, type: int64}}
      Color: string
      Name Length: {{type: int64, expr: 'LEN(Product[Color])'}}
      Shade: {{from: Color, labels: {{R: Red, B: Blue}}, else: Other}}
"""


@pytest.mark.parametrize("lake", ["Warehouse", "OneLake"])
def test_a_calculated_column_and_a_labels_column_on_a_direct_lake_table_are_refused(project_dir, lake):
    found = _errors(project_dir, LAKE_COLUMNS.format(expressions=ONELAKE, lake=lake, mode=""))
    assert _texts()["lake_column"].format(table="Product", column="Name Length") in found
    assert _texts()["lake_labels"].format(table="Product", column="Shade") in found


def test_a_calculated_column_on_a_directquery_table_over_a_published_semantic_model_is_accepted(project_dir):
    model, _ = _built(project_dir, LAKE_COLUMNS.format(expressions=ONELAKE, lake="Published", mode="    mode: directQuery\n"))
    assert {"Name Length", "Shade"} <= {c.name for c in model.table("Product").columns}


def test_a_directquery_entity_table_over_onelake_is_refused(project_dir):
    expected = _texts()["entity_direct_query"].format(table="Product", function="AzureStorage.DataLake", expression="OneLake")
    assert expected in _errors(project_dir, _queried("OneLake"))
