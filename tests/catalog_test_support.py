import json
import textwrap
from pathlib import Path

from spotultra.core.catalog import layout as catalog_layout

MODEL = """
name: Shop
expressions:
  Root: '"https://example.invalid/data" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]'
tables:
  Customer:
    m: '#table(type table [Id = number, Segment = text, SegmentSort = number], {{1, "A", 1}})'
    columns:
      Id: int64 hidden
      Segment: {type: string, sort_by: SegmentSort}
      SegmentSort: int64 hidden
  Order:
    m: '#table(type table [Id = number, CustomerId = number, Amount = number, Shipped = date], {})'
    columns:
      Id: int64
      CustomerId: int64 hidden
      Amount: decimal
      Shipped: date
measures:
  - {name: Revenue, expr: "SUM(Order[Amount])", format: "\\\\$#,0", folder: Sales}
  - {name: Orders, expr: "COUNTROWS(Order)"}
relationships:
  - Order[CustomerId] -> Customer[Id]
"""


REPORT = """
name: Shop Report
pages:
  - name: Overview
    filters: ["Customer[Segment] in A, B"]
    slicers: ['Order[Shipped]', 'Customer[Segment] "Segment"']
    figures: [Revenue, {Orders: Order count}]
    visuals:
      - bar: Revenue by segment
        category: Customer[Segment]
        values: [Revenue]
        sort: Revenue desc
      - table: Orders
        values: Order[Id], Revenue
        filters: ["Order[Id] not in 0"]
  - name: Detail
    drillthrough: Customer[Segment]
    hidden: true
    visuals:
      - matrix: Heat
        rows: Customer[Segment]
        values: [Orders]
        heatmap: true
"""


PLAIN_NAMES = (
    'semantic_model: "{name}"\nreport: "{name}"\ndiscovery: "{name} Discovery"\nprobe: "{name} Probe"\n'
    'profiling_lakehouse: "lh_{name}"\nprofiling_notebook: "nb_{name}"\nprofiling_pipeline: "pl_{name}"\n'
)


SOURCES_AS_M = [
    {
        "type": "Sql",
        "path": "srv.database.windows.net;Sales",
        "data_source": {"datasourceType": "Sql", "connectionDetails": {"server": "srv.database.windows.net", "database": "Sales"}},
        "source_m": "Sql.Database(Server, Database)",
        "params": {"Server": "srv.database.windows.net", "Database": "Sales"},
        "override": ("Database", "Finance"),
        "text": textwrap.dedent(
            """\
            parameters:
              Server: {about: the server}
              Database: {about: the database}
            params: {Server: srv.database.windows.net, Database: Sales}
            source_m: Sql.Database(Server, Database)
            list_m: 'Table.SelectColumns(Table.SelectRows(Source, each [Kind] = "Table"), {"Name"})'
            table_m: 'Source{[Schema = "dbo", Item = "{{Name}}"]}[Data]'
            """
        ),
    },
    {
        "type": "OData",
        "path": "https://services.example/odata/v4",
        "data_source": {"datasourceType": "OData", "connectionDetails": {"url": "https://services.example/odata/v4"}},
        "source_m": 'OData.Feed(ServiceRoot, null, [Implementation = "2.0"])',
        "params": {"ServiceRoot": "https://services.example/odata/v4", "Top": "0100"},
        "override": ("Top", "250"),
        "text": textwrap.dedent(
            """\
            parameters:
              ServiceRoot: {about: the feed's service root}
              Top: {about: rows read per entity set, type: Number, default: 1000}
            params: {ServiceRoot: "https://services.example/odata/v4", Top: 0100}
            source_m: 'OData.Feed(ServiceRoot, null, [Implementation = "2.0"])'
            list_m: 'Table.SelectColumns(Source, {"Name"})'
            table_m: 'Table.FirstN(Source{[Name = "{{Name}}"]}[Data], Top)'
            """
        ),
    },
    {
        "type": "AzureDataLakeStorage",
        "path": "https://acct.dfs.core.windows.net/silver/crm",
        "data_source": {"datasourceType": "AzureDataLakeStorage", "connectionDetails": {"server": "acct.dfs.core.windows.net", "path": "/silver/crm"}},
        "source_m": 'AzureStorage.DataLake("https://acct.dfs.core.windows.net/silver/crm")',
        "params": {},
        "override": ("Sample", "10"),
        "text": textwrap.dedent(
            """\
            params: {}
            source_m: 'AzureStorage.DataLake("https://acct.dfs.core.windows.net/silver/crm")'
            list_m: 'Table.SelectColumns(Table.SelectRows(Source, each [Extension] = ".csv"), {"Name"})'
            table_m: 'Csv.Document(Source{[Name = "{{Name}}"]}[Content])'
            """
        ),
    },
]


TENANT = "00000000-0000-4000-8000-0000000000cc"


WORKSPACE = "00000000-0000-4000-8000-0000000000aa"


BOUND_MODEL = "00000000-0000-4000-8000-0000000000bb"


MODEL_PROJECT = "00000000-0000-4000-8000-000000000001"


REPORT_PROJECT = "00000000-0000-4000-8000-000000000002"


def install_data_folder(base: Path, monkeypatch, tenant: str | None = TENANT, catalog: bool = True) -> Path:
    data = base / "spotultra-data"
    data.mkdir(parents=True, exist_ok=True)
    if catalog:
        (data / "catalog").mkdir(exist_ok=True)
    if tenant:
        (data / "tenant.json").write_text(json.dumps({"tenant_id": tenant}))
    home = base / "dot"
    home.mkdir(exist_ok=True)
    (home / "settings.yaml").write_text(f"mcp:\n  data_root: {data}\n")
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(home))
    return data


def make_project(catalog: Path, kind: str, guid: str, settings: str, directory: Path | None = None) -> Path:
    home = catalog / catalog_layout.PROJECTS_DIR / kind / guid
    home.mkdir(parents=True, exist_ok=True)
    folder = directory or home
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "spotultra.yaml").write_text(f"project: {guid}\n{settings}")
    (home / "project.json").write_text(json.dumps({"project": guid, "kind": kind, "directory": str(folder.resolve())}))
    return folder


# The slots the shipped default template held before it moved to regions; tests of slot placement use them.
FORMER_DEFAULT_SLOTS = [
    {"role": "title", "x": 24, "y": 8, "width": 584, "height": 40},
    {"role": "subtitle", "x": 24, "y": 48, "width": 584, "height": 24},
    {"role": "slicer", "x": 624, "y": 8, "width": 200, "height": 64, "slicer": {"mode": "between", "field_type": "date"}},
    {"role": "slicer", "x": 840, "y": 8, "width": 200, "height": 64, "slicer": {"mode": "dropdown"}},
    {"role": "slicer", "x": 1056, "y": 8, "width": 200, "height": 64, "slicer": {"mode": "tiles"}},
    {"role": "figure", "x": 24, "y": 96, "width": 296, "height": 88},
    {"role": "figure", "x": 336, "y": 96, "width": 296, "height": 88},
    {"role": "figure", "x": 648, "y": 96, "width": 296, "height": 88},
    {"role": "figure", "x": 960, "y": 96, "width": 296, "height": 88},
    {
        "role": "visual",
        "x": 24,
        "y": 200,
        "width": 608,
        "height": 240,
        "visual": {"kind": "chart", "visual": "column", "preview_component": "column_comparison"},
    },
    {"role": "visual", "x": 648, "y": 200, "width": 608, "height": 240, "visual": {"kind": "chart", "visual": "bar", "preview_component": "bar"}},
    {"role": "visual", "x": 24, "y": 456, "width": 608, "height": 240, "visual": {"kind": "chart", "visual": "donut", "preview_component": "donut"}},
    {"role": "visual", "x": 648, "y": 456, "width": 608, "height": 240, "visual": {"kind": "chart", "visual": "line", "preview_component": "line_comparison"}},
]


def use_slotted_template(root=None) -> None:
    from spotultra.core import settings
    from spotultra.core.catalog import records as catalog_records
    from spotultra.core.catalog import roots as catalog_roots

    settings.set_values(catalog_records.report_template_dir(root or catalog_roots.catalog_root()), {"layout": {"slots": FORMER_DEFAULT_SLOTS}})
