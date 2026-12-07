import pytest
from pbip_test_support import published_tree

from spotultra.core.model import tmdl
from spotultra.core.model.semantic import Column, Measure, Model, Table

SQL = {"Source": 'let\n    Source = Sql.Database("srv.example.net", "wh_sales")\nin\n    Source'}
ONELAKE = {
    "WorkspaceId": '"11111111-2222-3333-4444-555555555555" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]',
    "LakehouseId": '"66666666-7777-8888-9999-000000000000" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]',
    "OneLake": 'let\n    Source = AzureStorage.DataLake("https://onelake.dfs.fabric.microsoft.com/" & WorkspaceId & "/" & LakehouseId, '
    "[HierarchicalNavigation = true])\nin\n    Source",
}
SOURCES = {"sql": (SQL, "Source"), "onelake": (ONELAKE, "OneLake")}
NAVIGATION = 'let\n    Raw = {source}{{[Schema="dbo",Item="{item}"]}}[Data]\nin\n    Raw'


def _m_table(name: str, source: str, mode: str | None = None) -> Table:
    return Table(name, NAVIGATION.format(source=SOURCES[source][1], item=name), [Column("Id", "int64")], mode=mode)


def _entity_table(name: str, entity: str, source: str, mode: str | None, schema: str | None = None) -> Table:
    columns = [Column("Product Key", "int64", source="ProductID"), Column("Product", source="ProductName")]
    return Table(name, "", columns, mode=mode, entity=entity, schema=schema, expression=SOURCES[source][1])


def _write(tmp_path, tables: list[Table], source: str = "sql"):
    model = Model("Modes", tables, expressions=dict(SOURCES[source][0]))
    root = published_tree(tmdl.write(model, tmp_path / "out"), tmp_path / "tree")
    definition = root / "definition"
    files = dict(zip([t.name for t in tables], tmdl.file_names([t.name for t in tables]), strict=True))
    return {n: (definition / "tables" / f"{f}.tmdl").read_text() for n, f in files.items()}, (definition / "database.tmdl").read_text()


@pytest.mark.parametrize("source", ["sql", "onelake"])
@pytest.mark.parametrize(("mode", "written"), [(None, "import"), ("import", "import"), ("directQuery", "directQuery"), ("dual", "dual")])
def test_m_table_partition_carries_its_mode(tmp_path, source, mode, written):
    tables, _ = _write(tmp_path, [_m_table("Sales", source, mode)], source)
    item = SOURCES[source][1]
    expected = f'\tpartition Sales = m\n\t\tmode: {written}\n\t\tsource =\n\t\t\t\tlet\n\t\t\t\t    Raw = {item}{{[Schema="dbo",Item="Sales"]}}[Data]\n'
    assert expected in tables["Sales"]
    assert tables["Sales"].endswith("\t\t\t\tin\n\t\t\t\t    Raw\n\n")


@pytest.mark.parametrize(
    ("source", "mode", "schema", "block"),
    [
        ("sql", "directLake", "dbo", "\t\tmode: directLake\n\t\tsource\n\t\t\tentityName: DimProduct\n\t\t\tschemaName: dbo\n\t\t\texpressionSource: Source\n"),
        ("sql", "directQuery", None, "\t\tmode: directQuery\n\t\tsource\n\t\t\tentityName: DimProduct\n\t\t\texpressionSource: Source\n"),
        ("onelake", "directLake", None, "\t\tmode: directLake\n\t\tsource\n\t\t\tentityName: DimProduct\n\t\t\texpressionSource: OneLake\n"),
        (
            "onelake",
            "directQuery",
            "sales",
            "\t\tmode: directQuery\n\t\tsource\n\t\t\tentityName: DimProduct\n\t\t\tschemaName: sales\n\t\t\texpressionSource: OneLake\n",
        ),
    ],
)
def test_entity_table_partition(tmp_path, source, mode, schema, block):
    tables, _ = _write(tmp_path, [_entity_table("Product", "DimProduct", source, mode, schema)], source)
    assert tables["Product"].endswith("\tpartition Product = entity\n" + block + "\n")
    assert "source =" not in tables["Product"]


def test_entity_partition_matches_the_tenant_accepted_form(tmp_path):
    tables, level = _write(tmp_path, [_entity_table("Sales", "SalesOrderLineItem", "onelake", "directLake", "dbo")], "onelake")
    accepted = (
        "\tpartition Sales = entity\n\t\tmode: directLake\n\t\tsource\n"
        "\t\t\tentityName: SalesOrderLineItem\n\t\t\tschemaName: dbo\n\t\t\texpressionSource: OneLake\n"
    )
    assert tables["Sales"].endswith(accepted + "\n")
    assert level == "database\n\tcompatibilityLevel: 1604\n"


def test_entity_table_without_mode_is_direct_lake(tmp_path):
    tables, level = _write(tmp_path, [_entity_table("Product", "DimProduct", "sql", None)])
    assert "\tpartition Product = entity\n\t\tmode: directLake\n" in tables["Product"]
    assert level.endswith("compatibilityLevel: 1604\n")


def test_entity_table_with_a_quoted_name(tmp_path):
    tables, _ = _write(tmp_path, [_entity_table("Order Lines", "SalesOrderLineItem", "onelake", "directLake", "dbo")], "onelake")
    text = tables["Order Lines"]
    assert text.startswith("table 'Order Lines'\n")
    assert "\tpartition 'Order Lines' = entity\n\t\tmode: directLake\n\t\tsource\n\t\t\tentityName: SalesOrderLineItem\n" in text


@pytest.mark.parametrize("source", ["sql", "onelake"])
def test_column_source_names_the_source_column(tmp_path, source):
    table = _entity_table("Product", "DimProduct", source, "directLake")
    table.columns += [Column("List Price", "decimal"), Column("Label", expr="Product[Product]", source="ProductName")]
    tables, _ = _write(tmp_path, [table], source)
    text = tables["Product"]
    assert "\tcolumn 'Product Key'\n\t\tdataType: int64\n\t\tsummarizeBy: none\n\t\tsourceColumn: ProductID\n" in text
    assert "\tcolumn Product\n\t\tdataType: string\n\t\tsummarizeBy: none\n\t\tsourceColumn: ProductName\n" in text
    assert "\tcolumn 'List Price'\n\t\tdataType: decimal\n\t\tsummarizeBy: none\n\t\tsourceColumn: List Price\n" in text
    assert "\tcolumn Label = Product[Product]\n\t\tdataType: string\n\t\tsummarizeBy: none\n\n" in text


def test_m_column_with_source_reads_it(tmp_path):
    table = _m_table("Sales", "sql")
    table.columns += [Column("Amount", "decimal", source="LineTotal")]
    tables, _ = _write(tmp_path, [table])
    assert "\tcolumn Id\n\t\tdataType: int64\n\t\tsummarizeBy: none\n\t\tsourceColumn: Id\n" in tables["Sales"]
    assert "\tcolumn Amount\n\t\tdataType: decimal\n\t\tsummarizeBy: none\n\t\tsourceColumn: LineTotal\n" in tables["Sales"]


@pytest.mark.parametrize(
    ("tables", "source", "level"),
    [
        (lambda: [_m_table("Sales", "sql")], "sql", 1567),
        (lambda: [_m_table("Sales", "onelake", "directQuery"), _m_table("Product", "onelake", "dual")], "onelake", 1567),
        (lambda: [_entity_table("Product", "DimProduct", "sql", "directQuery", "dbo")], "sql", 1567),
        (lambda: [_entity_table("Product", "DimProduct", "sql", "directLake", "dbo")], "sql", 1604),
        (
            lambda: [_entity_table("Product", "Product", "onelake", "directLake"), _entity_table("Sales", "SalesOrderLineItem", "onelake", "directQuery")],
            "onelake",
            1604,
        ),
    ],
)
def test_compatibility_level_follows_direct_lake_tables(tmp_path, tables, source, level):
    _, database = _write(tmp_path, tables(), source)
    assert database == f"database\n\tcompatibilityLevel: {level}\n"


def test_composite_model_writes_each_table_in_its_own_mode(tmp_path):
    measures = Table("_Measures", "#table(type table [x = text], {})", [Column("x", hidden=True)], [Measure("Rows", "COUNTROWS(Sales)")])
    tables, level = _write(tmp_path, [_m_table("Sales", "sql", "directQuery"), _m_table("Product", "sql", "dual"), _m_table("Region", "sql"), measures])
    assert "\tpartition Sales = m\n\t\tmode: directQuery\n\t\tsource =\n" in tables["Sales"]
    assert "\tpartition Product = m\n\t\tmode: dual\n\t\tsource =\n" in tables["Product"]
    assert "\tpartition Region = m\n\t\tmode: import\n\t\tsource =\n" in tables["Region"]
    assert "\tpartition _Measures = m\n\t\tmode: import\n\t\tsource =\n\t\t\t\t#table(type table [x = text], {})\n" in tables["_Measures"]
    assert level == "database\n\tcompatibilityLevel: 1567\n"
