import json

import pytest

from spotultra.cli import parser
from spotultra.core.summary import model, render, report, tmdl
from spotultra.errors import ProjectError
from spotultra.workflows import extract

SALES = """/// Order lines
table 'Sales ''Lines'''
\tlineageTag: 1

\t/// Net revenue
\tmeasure Revenue = SUM(Sales[Amount])
\t\tformatString: \\$#,0
\t\tdisplayFolder: Money

\tmeasure 'Revenue LY' =
\t\t\tVAR y = [Revenue]

\t\t\tRETURN
\t\t\t    CALCULATE(y, SAMEPERIODLASTYEAR('Date'[Date]))
\t\tisHidden

\t\tformatStringDefinition = SELECTEDMEASUREFORMATSTRING()

\tmeasure Fenced = ```
\t\t\tSUM(Sales[Amount])
\t\t\t```

\tcolumn Amount
\t\tdataType: decimal
\t\tsourceColumn: Amount

\tcolumn Band = IF(Sales[Amount] > 100, "big", "small")
\t\tdataType: string
\t\tisHidden

\thierarchy Geo
\t\tlevel Country
\t\t\tcolumn: Country

\tpartition Sales = m
\t\tmode: import
\t\tsource =
\t\t\t\tlet
\t\t\t\t    Source = Csv.Document(Web.Contents("https://example.invalid/sales.csv")),
\t\t\t\t    Typed = Table.TransformColumnTypes(Source, {})
\t\t\t\tin
\t\t\t\t    Typed

\tannotation PBI_ResultType = Table
"""

PARAMETER = """table Pick
\tcolumn Pick
\t\tsourceColumn: [Value1]

\tcolumn 'Pick Fields'
\t\tisHidden
\t\textendedProperty ParameterMetadata =
\t\t\t\t{"version": 3, "kind": 2}

\tpartition Pick = calculated
\t\tmode: import
\t\tsource = {("Revenue", NAMEOF('Sales ''Lines'''[Revenue]), 0)}
"""

GROUP = """table Units
\tcalculationGroup
\t\tcalculationItem Thousands = SELECTEDMEASURE() / 1000

\tcolumn Name
\t\tdataType: string
"""

AUTO = """table LocalDateTable_123
\tisHidden
\tshowAsVariationsOnly
"""

RELATIONSHIPS = """relationship a1
\tfromColumn: 'Sales ''Lines'''.CustomerId
\ttoColumn: Customer.Id
\tcrossFilteringBehavior: bothDirections

relationship a2
\tisActive: false
\tfromCardinality: one
\tfromColumn: Sales.Date
\ttoColumn: LocalDateTable_123.Date
"""

MODEL_FILES = {
    "definition/tables/Sales.tmdl": SALES,
    "definition/tables/Pick.tmdl": PARAMETER,
    "definition/tables/Units.tmdl": GROUP,
    "definition/tables/LocalDateTable_123.tmdl": AUTO,
    "definition/relationships.tmdl": RELATIONSHIPS,
    "definition/functions.tmdl": "/// Doubles\nfunction 'lib.Double' = (x: number) => x * 2\n",
    "definition/roles/Reader.tmdl": 'role Reader\n\tmodelPermission: read\n\n\ttablePermission Customer = Customer[Region] = "West"\n',
}


def column(entity, prop, alias=False):
    return {"Column": {"Expression": {"SourceRef": {"Source" if alias else "Entity": entity}}, "Property": prop}}


def measure(entity, prop, alias=False):
    return {"Measure": {"Expression": {"SourceRef": {"Source" if alias else "Entity": entity}}, "Property": prop}}


TITLE = {"title": [{"properties": {"text": {"expr": {"Literal": {"Value": "'Revenue by year'"}}}}}]}
YEAR = {
    "HierarchyLevel": {
        "Expression": {"Hierarchy": {"Expression": {"PropertyVariationSource": {"Expression": {"SourceRef": {"Entity": "Sales"}}, "Property": "Date"}}}},
        "Level": "Year",
    }
}
PBIR_FILES = {
    "definition/report.json": json.dumps(
        {
            "themeCollection": {"baseTheme": {"name": "CY25SU12"}, "customTheme": {"name": "Dark"}},
            "publicCustomVisuals": ["htmlContent443BE3AD55E043BF878BED274D3A6855"],
            "resourcePackages": [{"name": "RegisteredResources", "items": [{"type": "Image"}, {"type": "CustomTheme"}]}],
            "filterConfig": {"filters": [{"field": column("Customer", "Region")}]},
        }
    ),
    "definition/pages/pages.json": json.dumps({"pageOrder": ["p2", "p1"]}),
    "definition/pages/p1/page.json": json.dumps({"displayName": "Tip", "width": 320, "height": 240, "type": "Tooltip", "visibility": "HiddenInViewMode"}),
    "definition/pages/p2/page.json": json.dumps(
        {"displayName": "Overview", "width": 1280, "height": 720, "filterConfig": {"filters": [{"field": column("Sales", "Band")}]}}
    ),
    "definition/pages/p2/visuals/a/visual.json": json.dumps(
        {
            "visual": {
                "visualType": "lineChart",
                "visualContainerObjects": TITLE,
                "query": {
                    "queryState": {
                        "Category": {"projections": [{"field": YEAR}]},
                        "Y": {
                            "projections": [
                                {"field": measure("Sales", "Revenue")},
                                {"field": {"Aggregation": {"Expression": column("Sales", "Amount"), "Function": 1}}},
                            ]
                        },
                    }
                },
            }
        }
    ),
    "definition/pages/p2/visuals/b/visual.json": json.dumps({"visual": {"visualType": "shape"}}),
    "definition/pages/p2/visuals/c/visual.json": json.dumps({"visualGroup": {"displayName": "Header"}}),
    "definition/pages/p2/visuals/d/visual.json": json.dumps(
        {"visual": {"visualType": "htmlContent443BE3AD55E043BF878BED274D3A6855", "query": {"queryState": {"content": {"projections": [{"queryRef": "x.y"}]}}}}}
    ),
    "definition/bookmarks/b1.bookmark.json": json.dumps({"displayName": "Default view"}),
}


def legacy_files():
    select = [{**measure("s", "Revenue", alias=True), "Name": "Sales.Revenue"}, {**column("c", "Region", alias=True), "Name": "Customer.Region"}]
    chart = {
        "singleVisual": {
            "visualType": "clusteredBarChart",
            "projections": {"Category": [{"queryRef": "Customer.Region"}], "Y": [{"queryRef": "Sales.Revenue"}]},
            "prototypeQuery": {"From": [{"Name": "s", "Entity": "Sales"}, {"Name": "c", "Entity": "Customer"}], "Select": select},
            "vcObjects": TITLE,
        }
    }
    sections = [
        {"ordinal": 1, "displayName": "Tip", "width": 320, "height": 240, "config": json.dumps({"type": 1, "visibility": 1}), "visualContainers": []},
        {
            "ordinal": 0,
            "displayName": "Main",
            "width": 1920,
            "height": 1080,
            "config": "{}",
            "filters": json.dumps([{"expression": column("Sales", "Band")}]),
            "visualContainers": [{"config": json.dumps(chart)}, {"config": json.dumps({"singleVisualGroup": {"displayName": "G"}})}],
        },
    ]
    config = {
        "themeCollection": {"baseTheme": {"name": "CY24SU10"}},
        "bookmarks": [{"displayName": "Nav", "children": [{"displayName": "Open"}]}, {"displayName": "Reset"}],
    }
    data = {
        "config": json.dumps(config),
        "sections": sections,
        "publicCustomVisuals": ["WordCloud1447959067750"],
        "resourcePackages": [{"resourcePackage": {"name": "RegisteredResources", "items": [{"type": 100}, {"type": 100}]}}],
    }
    return {"report.json": json.dumps(data)}


def test_tmdl_reads_objects_properties_flags_and_expressions():
    table = tmdl.parse(SALES)[0]
    assert (table.kind, table.name, table.desc) == ("table", "Sales 'Lines'", "Order lines")
    revenue, last_year, fenced = table.all("measure")
    assert (revenue.expr, revenue.props["formatString"], revenue.desc) == ("SUM(Sales[Amount])", "\\$#,0", "Net revenue")
    assert last_year.expr == "VAR y = [Revenue]\n\nRETURN\n    CALCULATE(y, SAMEPERIODLASTYEAR('Date'[Date]))"
    assert last_year.flag("isHidden") and last_year.first("formatStringDefinition").expr == "SELECTEDMEASUREFORMATSTRING()"
    assert fenced.expr == "SUM(Sales[Amount])"
    band = table.all("column")[1]
    assert band.expr == 'IF(Sales[Amount] > 100, "big", "small")' and band.flag("isHidden") and band.props["dataType"] == "string"
    partition = table.first("partition")
    assert partition.expr == "m" and partition.props == {"mode": "import"} and partition.first("source").expr.startswith("let\n    Source = Csv.Document(")
    assert tmdl.column_ref("'Sales ''Lines'''.'Customer Id'") == "Sales 'Lines'[Customer Id]" and tmdl.column_ref("Customer.Id") == "Customer[Id]"


def test_model_reads_tables_kinds_relationships_functions_and_roles():
    m = model.read(MODEL_FILES)
    assert [t.name for t in m.tables] == ["Pick", "Sales 'Lines'", "Units"] and m.auto_dates == 1
    pick, sales, units = m.tables
    assert pick.kind == "field parameter" and "NAMEOF" in pick.source
    assert units.kind == "calculation group" and units.items == [("Thousands", "SELECTEDMEASURE() / 1000")]
    assert sales.kind == "import" and sales.file == "definition/tables/Sales.tmdl" and sales.hierarchies == ["Geo (Country)"]
    assert [(c.name, c.type, c.hidden) for c in sales.columns] == [("Amount", "decimal", False), ("Band", "string", True)]
    assert [(x.name, x.folder, x.hidden, x.dynamic_format) for x in sales.measures] == [
        ("Revenue", "Money", False, False),
        ("Revenue LY", "", True, True),
        ("Fenced", "", False, False),
    ]
    assert [(r.source, r.cardinality, r.target, r.both, r.active) for r in m.relationships] == [
        ("Sales 'Lines'[CustomerId]", "*:1", "Customer[Id]", True, True)
    ]
    assert m.functions == [("lib.Double", "(x: number) => x * 2", "Doubles")]
    assert m.roles == [("Reader", [("Customer", 'Customer[Region] = "West"')])]


def test_pbir_report_reads_pages_in_order_with_fields_and_resources():
    r = report.read(PBIR_FILES)
    assert [(p.name, p.kind, p.hidden) for p in r.pages] == [("Overview", "", False), ("Tip", "Tooltip", True)]
    chart, shape, group, html = r.pages[0].visuals
    assert (chart.type, chart.title) == ("lineChart", "Revenue by year")
    assert chart.fields == {"Category": ["Sales[Date].Year"], "Y": ["[Revenue]", "Avg(Sales[Amount])"]}
    assert (shape.fields, group.type, group.title, html.fields) == ({}, "group", "Header", {"content": ["x.y"]})
    assert r.pages[0].filters == ["Sales[Band]"] and r.filters == ["Customer[Region]"]
    assert (r.themes, r.images, r.bookmarks) == (["CY25SU12", "Dark"], 1, ["Default view"])


def test_legacy_report_resolves_query_aliases_and_section_flags():
    r = report.read(legacy_files())
    assert [(p.name, p.width, p.kind, p.hidden) for p in r.pages] == [("Main", 1920, "", False), ("Tip", 320, "Tooltip", True)]
    chart, group = r.pages[0].visuals
    assert (chart.type, chart.title, chart.fields) == ("clusteredBarChart", "Revenue by year", {"Category": ["Customer[Region]"], "Y": ["[Revenue]"]})
    assert (group.type, group.title) == ("group", "G") and r.pages[0].filters == ["Sales[Band]"]
    assert (r.themes, r.images, r.bookmarks, r.custom_visuals) == (["CY24SU10"], 2, ["Nav/Open", "Reset"], ["WordCloud1447959067750"])


def test_field_text_renders_groups_arithmetic_and_unknown_kinds():
    assert report.field_text({"GroupRef": {"Expression": {"SourceRef": {"Entity": "Sales"}}, "Property": "Band (groups)"}}) == "Sales[Band (groups)]"
    arithmetic = {"Arithmetic": {"Left": measure("Sales", "Revenue"), "Right": measure("Sales", "Cost"), "Operator": 1}}
    assert report.field_text(arithmetic) == "([Revenue] - [Cost])"
    assert report.field_text({"Mystery": {}}) == "Mystery"


def test_summary_renders_model_and_report_compactly():
    text, stats = render.summarize("Shop", MODEL_FILES, PBIR_FILES, {"source": "/x/Shop.pbix", "report_format": "PBIR"})
    assert stats == {"tables": 3, "measures": 3, "relationships": 1, "pages": 2, "visuals": 4, "data_visuals": 2, "chars": len(text)}
    assert "Source: /x/Shop.pbix" in text and "Report format: PBIR" in text and ", 1 functions, 1 auto date tables omitted" in text
    assert "| Sales 'Lines' | import | 2 | 3 | Csv.Document, Web.Contents |" in text
    assert "- Sales 'Lines'[CustomerId] *:1 Customer[Id] both directions" in text
    assert "- **Revenue** (format \\$#,0, folder Money): Net revenue = `SUM(Sales[Amount])`" in text
    assert "- **Revenue LY** (dynamic format, hidden)" in text and "  ```dax" in text
    assert '  - Band° = `IF(Sales[Amount] > 100, "big", "small")`' in text
    assert '- lineChart "Revenue by year": Category=Sales[Date].Year; Y=[Revenue], Avg(Sales[Amount])' in text
    assert "- htmlContent: content=x.y" in text and "- other: 1 shape, 1 group" in text
    assert "### 2. Tip (320x240, Tooltip, hidden)" in text and "- Custom visuals: htmlContent443BE3AD55E043BF878BED274D3A6855" in text


def test_summary_elides_embedded_data_and_truncates_long_expressions():
    image = "data:image/png;base64," + "A" * 5000
    long_measure = "\n".join(f"\t\t\tVAR v{n} = {n}" for n in range(40))
    files = {"definition/tables/T.tmdl": f'table T\n\tmeasure Icon = "{image}"\n\n\tmeasure Long =\n{long_measure}\n\t\t\tRETURN v1\n'}
    text, _ = render.summarize("T", files, {})
    assert "A" * 200 not in text and '"data:image/png;base64,AAAAAAAAAAAAAAAAAA...(5022 chars)"' in text
    assert "VAR v29 = 29" in text and "VAR v30" not in text and "... 11 more lines in definition/tables/T.tmdl" in text


def test_relevant_skips_linguistic_metadata_and_static_resources():
    assert render.relevant("definition/tables/Sales.tmdl") and render.relevant("definition/pages/p/page.json") and render.relevant("definition.pbir")
    assert not render.relevant("definition/cultures/en-US.tmdl") and not render.relevant("StaticResources/RegisteredResources/theme.json")
    assert not render.relevant("StaticResources/RegisteredResources/logo.png")


def test_summaries_write_one_per_conversion_and_an_index(tmp_path):
    for name, files in (("Shop", PBIR_FILES), ("Old", legacy_files())):
        for rel, text in {**{f"{name}.SemanticModel/{k}": v for k, v in MODEL_FILES.items()}, **{f"{name}.Report/{k}": v for k, v in files.items()}}.items():
            (tmp_path / name / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name / rel).write_text(text)
    entries = [
        {"source": "/c/a/2025/reports/Shop.pbix", "conversion": "Shop", "status": "extracted", "report": "Shop/Shop.Report", "report_format": "PBIR"},
        {"source": "/c/b/Old.pbix", "conversion": "Old", "status": "failed", "report": "Old/Old.Report", "report_format": "PBIR-Legacy", "last_error": "x"},
        {"source": "/c/b/Broken.pbix", "conversion": "Broken", "status": "failed", "error": "import failed"},
    ]
    (tmp_path / "mapping.json").write_text(json.dumps({"conversions": entries}))
    result = extract.summaries(str(tmp_path))
    assert result["summaries"] == 2 and result["index"] == str(tmp_path / "index.md")
    assert (tmp_path / "Shop" / "summary.md").read_text().startswith("# Shop\n") and (tmp_path / "Old" / "summary.md").exists()
    index = (tmp_path / "index.md").read_text()
    assert "| [Old](Old/summary.md) | b | PBIR-Legacy | 2 | 1 | 3 | 3 | 1 |" in index and "| [Shop](Shop/summary.md) | a/2025/reports | PBIR |" in index
    assert "Broken" not in index


def test_summaries_need_an_extract_folder(tmp_path):
    with pytest.raises(ProjectError, match=r"mapping\.json"):
        extract.summaries(str(tmp_path))
    assert parser().parse_args(["summarize", "out"]).out == "out"
