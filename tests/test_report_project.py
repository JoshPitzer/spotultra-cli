import json
import re
import textwrap

import pytest
from conftest import REPORT

from spotultra.commands.design.templates import report_template
from spotultra.commands.develop import check, dictionary, edit, evidence, ship, verify
from spotultra.commands.develop import guide as guide_cmd
from spotultra.commands.develop import init as init_cmd
from spotultra.commands.operate import query as query_cmd
from spotultra.commands.operate import refresh as refresh_cmd
from spotultra.commands.operate import schedule as schedule_cmd
from spotultra.commands.shared import publish, target
from spotultra.commands.sources import discover
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.model import shape
from spotultra.core.project import load
from spotultra.errors import ProjectError, SpecError

TABLES = [
    {"Name": "Customer", "IsHidden": False, "Description": "One row per customer."},
    {"Name": "Order", "IsHidden": False, "Description": None},
    {"Name": "_Measures", "IsHidden": True, "Description": "Measures."},
    {"Name": "LocalDateTable_1", "IsHidden": True, "Description": None},
]
COLUMNS = [
    {"Table": "Customer", "Name": "RowNumber-1", "Type": "RowNumber", "DataType": "Integer", "IsHidden": True},
    {"Table": "Customer", "Name": "Id", "Type": "Data", "DataType": "Integer", "IsHidden": True, "SummarizeBy": "None"},
    {"Table": "Customer", "Name": "Segment", "Type": "Data", "DataType": "Text", "IsHidden": False, "SortByColumn": "SegmentSort", "Description": "Segment."},
    {"Table": "Customer", "Name": "SegmentSort", "Type": "Data", "DataType": "Integer", "IsHidden": True},
    {"Table": "Order", "Name": "Id", "Type": "Data", "DataType": "Integer", "IsHidden": False, "SummarizeBy": "None"},
    {"Table": "Order", "Name": "CustomerId", "Type": "Data", "DataType": "Integer", "IsHidden": True},
    {"Table": "Order", "Name": "Amount", "Type": "Data", "DataType": "Decimal", "IsHidden": False, "FormatString": "#,0.00", "DisplayFolder": "Money"},
    {"Table": "Order", "Name": "Shipped", "Type": "Data", "DataType": "DateTime", "IsHidden": False, "DataCategory": "Regular"},
    {"Table": "LocalDateTable_1", "Name": "Date", "Type": "Data", "DataType": "DateTime", "IsHidden": True},
]
MEASURES = [
    {
        "Table": "_Measures",
        "Name": "Revenue",
        "Expression": "SUM(Order[Amount])",
        "FormatString": "\\$#,0",
        "DisplayFolder": "Sales",
        "IsHidden": False,
        "Description": "Invoiced.",
    },
    {"Table": "_Measures", "Name": "Orders", "Expression": "COUNTROWS(Order)", "IsHidden": False},
]
RELATIONSHIPS = [
    {"FromTable": "Order", "FromColumn": "CustomerId", "ToTable": "Customer", "ToColumn": "Id", "IsActive": True, "CrossFilteringBehavior": "OneDirection"},
    {
        "FromTable": "Order",
        "FromColumn": "Shipped",
        "ToTable": "LocalDateTable_1",
        "ToColumn": "Date",
        "IsActive": True,
        "CrossFilteringBehavior": "OneDirection",
    },
]


def _xmla_only(original):
    return lambda section, key: "powerbi://example" if key == "powerbi_xmla" else original(section, key)


def _rows(query: str) -> list[dict]:
    for key, rows in (
        ("INFO.VIEW.TABLES", TABLES),
        ("INFO.VIEW.COLUMNS", COLUMNS),
        ("INFO.VIEW.MEASURES", MEASURES),
        ("INFO.VIEW.RELATIONSHIPS", RELATIONSHIPS),
    ):
        if key in query:
            return rows
    if "SUMMARIZECOLUMNS" in query:
        return [{"x": 1}]
    return [{name: 1 for name in re.findall(r'"(\w+)", ', query)}]


class Service:
    def __init__(self):
        self.calls = []
        self.workspaces = {"Reports": "ws-reports", "Analytics": "ws-analytics"}
        self.items = {("ws-analytics", "SemanticModel", "Shop"): "model-1"}

    def workspace_id(self, workspace):
        return self.workspaces[workspace]

    def workspace_name(self, workspace):
        return next(k for k, v in self.workspaces.items() if v == workspace)

    def find(self, workspace, item_type, name):
        return self.items.get((workspace, item_type, name))

    def deploy(self, workspace, item_type, name, parts, existing):
        self.calls.append(("deploy", workspace, item_type, name))
        self.items[(workspace, item_type, name)] = existing or f"{item_type}-id"
        return {"type": item_type, "name": name, "id": self.items[(workspace, item_type, name)], "created": existing is None}

    def report(self, workspace, report_id):
        return {"datasetId": "model-1"}

    def report_url(self, workspace, report_id):
        return "url"

    def execute_dax(self, workspace, model, query):
        self.calls.append(("dax", workspace, model))
        return _rows(query)


@pytest.fixture
def report_project(catalog_root, monkeypatch):
    tmp_path = catalog_root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR / "00000000-0000-4000-8000-000000000002"
    tmp_path.mkdir()
    (tmp_path / "spotultra.yaml").write_text("name: Pipeline Review\nworkspace: Reports\nmodel: Shop\nmodel_workspace: Analytics\n")
    (tmp_path / "report.yaml").write_text(textwrap.dedent(REPORT).replace("name: Shop Report\n", ""))
    fake = Service()
    for module in (ship, publish, target):
        monkeypatch.setattr(module, "fabric", fake)
        monkeypatch.setattr(module, "powerbi", fake)
    monkeypatch.setattr(init_cmd, "fabric", fake)
    for module in (query_cmd, refresh_cmd, schedule_cmd, verify):
        monkeypatch.setattr(module, "powerbi", fake)
    monkeypatch.setattr(publish.config, "get", _xmla_only(publish.config.get))
    monkeypatch.setattr(evidence.inspect, "run", lambda p: {"workspace_id": "ws-analytics", "model_id": "model-1", "model": {"name": "Shop"}})
    return tmp_path, fake


def test_shape_from_rows_maps_types_and_drops_generated_objects():
    priced = [*COLUMNS, {"Table": "Order", "Name": "Price", "Type": "Data", "DataType": "Number", "IsHidden": False}]
    assert next(c for c in shape.from_rows("Shop", TABLES, priced, MEASURES, RELATIONSHIPS).table("Order").columns if c.name == "Price").type == "double"
    model = shape.from_rows("Shop", TABLES, COLUMNS, MEASURES, RELATIONSHIPS)
    assert [t.name for t in model.tables] == ["Customer", "Order", "_Measures"]
    customer = model.table("Customer")
    assert [c.name for c in customer.columns] == ["Id", "Segment", "SegmentSort"]
    assert customer.desc == "One row per customer."
    segment = next(c for c in customer.columns if c.name == "Segment")
    assert (segment.type, segment.sort_by, segment.hidden, segment.desc) == ("string", "SegmentSort", False, "Segment.")
    amount = next(c for c in model.table("Order").columns if c.name == "Amount")
    assert (amount.type, amount.format, amount.folder, amount.category) == ("decimal", "#,0.00", "Money", None)
    assert model.measures() == {"Revenue": "_Measures", "Orders": "_Measures"}
    assert [(r.from_table, r.to_table) for r in model.relationships] == [("Order", "Customer")]


def test_project_with_model_reference_is_report_only_and_excludes_model_files(tmp_path):
    (tmp_path / "spotultra.yaml").write_text("name: R\nworkspace: W\nmodel: Shop\n")
    project = load(tmp_path)
    assert project.report_only and project.model == "Shop" and project.model_workspace is None
    (tmp_path / "model.yaml").write_text("name: Shop\n")
    with pytest.raises(ProjectError, match=r"model\.yaml is also present"):
        load(tmp_path)
    (tmp_path / "model.yaml").unlink()
    (tmp_path / "checks.yaml").write_text("[]\n")
    with pytest.raises(ProjectError, match=r"does not run checks\.yaml"):
        load(tmp_path)
    (tmp_path / "checks.yaml").unlink()
    (tmp_path / "spotultra.yaml").write_text("name: R\nworkspace: W\nmodel_workspace: A\n")
    with pytest.raises(ProjectError, match="`model_workspace` needs `model`"):
        load(tmp_path)
    (tmp_path / "spotultra.yaml").write_text("name: R\nworkspace: W\nmodel: Shop\nreport_template: House\n")
    assert load(tmp_path).report_template == "House"
    (tmp_path / "spotultra.yaml").write_text("name: R\nworkspace: W\nmodel: Shop\nreport_template: ''\n")
    with pytest.raises(ProjectError, match="`report_template` is the id or name of a template"):
        load(tmp_path)


def test_init_model_writes_a_report_project(catalog_root, monkeypatch):
    tmp_path = catalog_root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR / "p"
    fake = Service()
    monkeypatch.setattr(init_cmd, "fabric", fake)
    text = init_cmd.run(str(tmp_path), None, [], "Reports", None, "Pipeline Review", False, "Shop", "Analytics")
    assert (tmp_path / "spotultra.yaml").read_text() == "name: Pipeline Review\nworkspace: Reports\nmodel: Shop\nmodel_workspace: Analytics\n"
    assert "binds to the deployed semantic model 'Shop' in workspace 'Analytics'" in text and "next: `spotultra dictionary`" in text
    with pytest.raises(ProjectError, match=r"--template .* or --model"):
        init_cmd.run(str(tmp_path / "x"), None, [], "Reports")
    with pytest.raises(ProjectError, match=r"--template .* or --model"):
        init_cmd.run(str(tmp_path / "x"), "adls-csv", [], "Reports", model="Shop")
    monkeypatch.chdir(catalog_root)
    house = report_template.run("new", None, name="House")
    text = init_cmd.run(str(tmp_path / "h"), None, [], "Reports", None, "Pipeline Review", False, "Shop", report_template="house")
    assert f"report_template: {house['report_template']}\n" in (tmp_path / "h" / "spotultra.yaml").read_text() and "report template: House" in text
    assert load(tmp_path / "h").report_template == house["report_template"]
    with pytest.raises(ProjectError, match="no report template is called 'Loft'"):
        init_cmd.run(str(tmp_path / "x"), None, [], "Reports", model="Shop", report_template="Loft")
    assert "report template: spotultra-default" in init_cmd.run(str(tmp_path / "d"), None, [], "Reports", model="Shop")


def test_check_and_dictionary_read_the_deployed_model(report_project):
    root, fake = report_project
    result = check.run(load(root))
    assert result["model"] == "Shop" and result["report"]["pages"] == 2 and "tables" not in result
    assert ("dax", "ws-analytics", "model-1") in fake.calls
    written = dictionary.run(load(root))
    text = (root / "dictionary.md").read_text()
    assert written["measures"] == 2 and "| Segment | string | Segment. |" in text and "Order[CustomerId] -> Customer[Id]" in text
    assert "| measure | folder | description |" in text and "| measure | format |" not in text
    (root / "report.yaml").write_text((root / "report.yaml").read_text().replace("values: [Revenue]", "values: [Profit]"))
    with pytest.raises(SpecError, match="unknown measure 'Profit'"):
        check.run(load(root))


def test_ship_deploys_only_the_report_bound_across_workspaces(report_project):
    root, fake = report_project
    result = ship.run(load(root), log=lambda line: None)
    deploys = [c for c in fake.calls if c[0] == "deploy"]
    assert deploys == [("deploy", "ws-reports", "Report", "Pipeline Review")]
    assert "model" not in result["stages"] and "checks" not in result["stages"] and "model shape" in result["stages"]
    assert result["report"]["report"] == "Pipeline Review" and result["verify"]["visuals"]["queried"] > 0
    assert "checks" not in result["verify"]
    connection = (root / "build" / "Pipeline Review.Report" / "definition.pbir").read_text()
    assert "powerbi://example/Analytics" in connection and "semanticmodelid=model-1" in connection
    assert all(c[1] == "ws-analytics" for c in fake.calls if c[0] == "dax")
    binding = json.loads((root / ".spotultra" / "evidence" / "binding.json").read_text())
    assert binding["referenced_model"] == "Shop" and binding["model_workspace"] == "Analytics" and binding["managed_here"] is False
    readme = (root / ".spotultra" / "evidence" / "README.md").read_text()
    assert "referenced (Analytics / Shop)" in readme and "Data source binding" not in readme and "Measures:" not in readme and "- Visuals:" in readme
    assert result["workflow"] == "prototype" and result["next"].startswith("prototype ready for review: url (report Report-id, model model-1); 0 errors. STOP")
    with pytest.raises(ProjectError, match="report project: the semantic model is Analytics / Shop"):
        ship.run(load(root), until="model", log=lambda line: None)


def test_model_commands_are_refused_in_a_report_project(report_project):
    root, _ = report_project
    project = load(root)
    for action in (
        lambda: discover.run(project, log=lambda line: None),
        lambda: edit.run(project, op="{set_measure: {name: x, expr: '1'}}"),
        lambda: refresh_cmd.run(project),
        lambda: schedule_cmd.run(project, None, "06:30", "GMT Standard Time", ["Monday"]),
        lambda: publish.deploy_model(project),
        lambda: publish.deploy_all(project),
    ):
        with pytest.raises(ProjectError, match="report project: the semantic model is Analytics / Shop"):
            action()


def test_guide_for_a_report_project_replaces_the_model_sections(report_project):
    root, _ = report_project
    text = guide_cmd.run(str(root))
    assert "## Report project" in text and "## model.yaml" not in text and "## checks.yaml" not in text
    assert "## report.yaml" in text and "## The report template" in text and "## Workflow" in text
    assert "## model.yaml" in guide_cmd.run(section="model")


def test_query_quotes_spaced_table_names_of_the_referenced_model(report_project, monkeypatch):
    root, fake = report_project
    sent = []
    original = fake.execute_dax
    fake.execute_dax = lambda w, m, q: sent.append(q) or original(w, m, q)
    monkeypatch.setitem(TABLES[0], "Name", "Close Horizon")
    try:
        query_cmd.run(load(root), 'SUMMARIZECOLUMNS(Close Horizon[Horizon], "v", [Revenue])')
    finally:
        monkeypatch.undo()
    assert any("'Close Horizon'[Horizon]" in q for q in sent)


def test_every_command_accepts_a_project_folder():
    from spotultra.cli import parser as cli_parser

    assert cli_parser.build().parse_args(["auth", "status", "-p", "x"]).project == "x"
    assert cli_parser.build().parse_args(["sources", "-p", "x"]).project == "x"
    assert cli_parser.build().parse_args(["guide"]).project == "."
