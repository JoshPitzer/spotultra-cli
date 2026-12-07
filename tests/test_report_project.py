import json
import re
import textwrap

import pytest
from catalog_test_support import BOUND_MODEL, REPORT, REPORT_PROJECT, make_project
from exchange_test_support import drive, replay
from pbip_test_support import published_tree

from spotultra import config
from spotultra.commands.design.templates import report_template
from spotultra.commands.develop import check, dictionary, edit, ship
from spotultra.commands.develop import guide as guide_cmd
from spotultra.commands.develop.init import command as init_cmd
from spotultra.commands.operate import query as query_cmd
from spotultra.commands.shared.publish import deployment
from spotultra.commands.shared.session import opening
from spotultra.commands.sources import discover
from spotultra.core import check_rules, pbip, settings
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import records as catalog_records
from spotultra.core.model import shape
from spotultra.core.project import load
from spotultra.errors import ProjectError, SpecError

REPORTS = "00000000-0000-4000-8000-0000000000a1"
ANALYTICS = "00000000-0000-4000-8000-0000000000a2"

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
    if "SUMMARIZECOLUMNS" in query:
        return [{"x": 1}]
    return [{name: 1 for name in re.findall(r'"(\w+)", ', query)}]


@pytest.fixture
def report_project(catalog_root, tenant, monkeypatch):
    settings_text = f"name: Pipeline Review\nworkspace: {REPORTS}\nmodel: {BOUND_MODEL}\nmodel_workspace: {ANALYTICS}\n"
    root = make_project(catalog_root, catalog_layout.INTERACTIVE_REPORTS_DIR, REPORT_PROJECT, settings_text)
    (root / "report.yaml").write_text(textwrap.dedent(REPORT).replace("name: Shop Report\n", ""))
    tenant.shape = {"tables": TABLES, "columns": COLUMNS, "measures": MEASURES, "relationships": RELATIONSHIPS}
    tenant.model = {"name": "Shop"}
    tenant.workspace = {"displayName": "Analytics", "type": "Workspace"}
    tenant.report = {"datasetId": BOUND_MODEL, "webUrl": "url"}
    tenant.query = _rows
    monkeypatch.setattr(config, "get", _xmla_only(config.get))
    return root, tenant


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
    (tmp_path / "spotultra.yaml").write_text(f"name: R\nworkspace: {REPORTS}\nmodel: {BOUND_MODEL}\n")
    project = load(tmp_path)
    assert project.report_only and project.model == BOUND_MODEL and project.model_workspace is None
    (tmp_path / "model.yaml").write_text("name: Shop\n")
    with pytest.raises(ProjectError, match=r"model\.yaml is also present"):
        load(tmp_path)
    (tmp_path / "model.yaml").unlink()
    (tmp_path / "checks.yaml").write_text("[]\n")
    with pytest.raises(ProjectError, match=r"does not run checks\.yaml"):
        load(tmp_path)
    (tmp_path / "checks.yaml").unlink()
    (tmp_path / "spotultra.yaml").write_text(f"name: R\nworkspace: {REPORTS}\nmodel_workspace: {ANALYTICS}\n")
    with pytest.raises(ProjectError, match="`model_workspace` needs `model`"):
        load(tmp_path)
    (tmp_path / "spotultra.yaml").write_text(f"name: R\nworkspace: {REPORTS}\nmodel: {BOUND_MODEL}\nreport_template: House\n")
    assert load(tmp_path).report_template == "House"
    (tmp_path / "spotultra.yaml").write_text(f"name: R\nworkspace: {REPORTS}\nmodel: {BOUND_MODEL}\nreport_template: ''\n")
    with pytest.raises(ProjectError, match="`report_template` is the id or name of a template"):
        load(tmp_path)


def test_init_model_writes_a_report_project(catalog_root, tmp_path, monkeypatch):
    folder = tmp_path / "reports"
    text = init_cmd.run(str(folder / "p"), False, None, [], REPORTS, None, "Pipeline Review", False, BOUND_MODEL, ANALYTICS)
    found = opening.open_project(folder / "p")
    assert (folder / "p" / "spotultra.yaml").read_text() == (
        f"project: {found.guid}\nname: Pipeline Review\nworkspace: {REPORTS}\nmodel: {BOUND_MODEL}\nmodel_workspace: {ANALYTICS}\n"
    )
    assert found.report_only and found.home == catalog_root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR / found.guid
    assert f"binds to the deployed semantic model '{BOUND_MODEL}' in workspace '{ANALYTICS}'" in text and "next: `spotultra dictionary`" in text
    with pytest.raises(ProjectError, match=r"--source-file .*\n--model"):
        init_cmd.run(str(folder / "x"), False, None, [], REPORTS)
    with pytest.raises(ProjectError, match=r"--source-file .*\n--model"):
        init_cmd.run(str(folder / "x"), False, "adls-csv", [], REPORTS, model=BOUND_MODEL)
    monkeypatch.chdir(catalog_root)
    house = report_template.run("new", None, name="House")
    text = init_cmd.run(str(folder / "h"), False, None, [], REPORTS, None, "Pipeline Review", False, BOUND_MODEL, report_template="house")
    assert f"report_template: {house['report_template']}\n" in (folder / "h" / "spotultra.yaml").read_text() and "report template: House" in text
    assert opening.open_project(folder / "h").report_template == house["report_template"]
    with pytest.raises(ProjectError, match="no report template is called 'Loft'"):
        init_cmd.run(str(folder / "x"), False, None, [], REPORTS, model=BOUND_MODEL, report_template="Loft")
    assert "report template: spotultra-default" in init_cmd.run(str(folder / "d"), False, None, [], REPORTS, model=BOUND_MODEL)


def test_check_and_dictionary_read_the_deployed_model(report_project):
    root, tenant = report_project
    result = replay(tenant, root, lambda project, work: check.run(project, work), command="check")
    assert result["model"] == "Shop" and result["report"]["pages"] == 2 and "tables" not in result
    bound = {"workspace": ANALYTICS, "item": BOUND_MODEL}
    assert tenant.calls[:2] == [("read_model_shape", bound), ("read_model", bound)]
    written = replay(tenant, root, lambda project, work: dictionary.run(project, work), command="dictionary")
    text = (root / "dictionary.md").read_text()
    assert written["measures"] == 2 and "| Segment | string | Segment. |" in text and "Order[CustomerId] -> Customer[Id]" in text
    assert "| measure | folder | description |" in text and "| measure | format |" not in text
    assert written["rules"] == guide_cmd.rules_section(check_rules.printed_by(dictionary.COMMAND), opening.open_project(root))
    (root / "report.yaml").write_text((root / "report.yaml").read_text().replace("values: [Revenue]", "values: [Profit]"))
    with pytest.raises(SpecError, match="unknown measure 'Profit'"):
        replay(tenant, root, lambda project, work: check.run(project, work), command="check")


@pytest.mark.parametrize("authored_name", [None, "Quarterly Revenue"])
def test_ship_deploys_only_the_report_bound_across_workspaces(report_project, tmp_path, authored_name):
    root, tenant = report_project
    if authored_name:
        path = root / "report.yaml"
        path.write_text(f"name: {authored_name}\n" + path.read_text())
    expected = authored_name or "Pipeline Review"
    result = replay(tenant, root, lambda project, work: ship.run(project, work, log=lambda line: None))
    deploys = [arguments for tool, arguments in tenant.calls if tool == "deploy_item"]
    assert deploys == [{"workspace": REPORTS, "type": "Report"}] and list(tenant.items) == [expected]
    assert "model" not in result["stages"] and "checks" not in result["stages"] and "model shape" in result["stages"]
    assert result["report"]["report"] == expected and result["verify"]["visuals"]["queried"] > 0
    assert "checks" not in result["verify"]
    assert pbip.identify(pbip.folder(root / "build", "report")) == ("Report", expected)
    connection = (published_tree(pbip.folder(root / "build", "report"), tmp_path) / "definition.pbir").read_text()
    assert "powerbi://example/Analytics" in connection and f"semanticmodelid={BOUND_MODEL}" in connection
    assert all(arguments == {"workspace": ANALYTICS, "item": BOUND_MODEL} for tool, arguments in tenant.calls if tool == "run_queries")
    project = opening.open_project(root)
    binding = json.loads((project.evidence / "binding.json").read_text())
    assert binding["referenced_model"] == BOUND_MODEL and binding["model_workspace"] == ANALYTICS and binding["managed_here"] is False
    inspected = json.loads((project.evidence / "inspect.json").read_text())
    assert inspected["report"]["datasetId"] == BOUND_MODEL and inspected["report_bound_to_intended_model"] is True
    readme = (project.evidence / "README.md").read_text()
    assert (
        f"referenced ({ANALYTICS} / {BOUND_MODEL})" in readme and "Data source binding" not in readme and "Measures:" not in readme and "- Visuals:" in readme
    )
    report_id = tenant.items[expected]
    assert result["workflow"] == "prototype" and result["next"].startswith(
        f"prototype ready for review: url (report {report_id}, model {BOUND_MODEL}); 0 errors. STOP"
    )
    with pytest.raises(ProjectError, match=f"report project: the semantic model is {ANALYTICS} / {BOUND_MODEL}"):
        replay(tenant, root, lambda project, work: ship.run(project, work, until="model", log=lambda line: None))


@pytest.mark.parametrize("native", [False, True])
def test_fixed_navigation_gap_reaches_user_and_repaired_handover(report_project, catalog_root, capsys, tmp_path, native):
    root, tenant = report_project
    pages = ["Overview", "Sales", "Customers", "Trends", "Exceptions"]
    report = [{"name": name} for name in pages]
    report[0]["tooltip"] = {"figures": []}
    report.insert(1, {"name": "Detail", "hidden": True})
    (root / "report.yaml").write_text(json.dumps({"pages": report}))
    template = catalog_records.report_template_dir(catalog_root)
    slots = [{"role": "navigation", "x": 30, "y": 10 + 60 * i, "width": 180, "height": 48} for i in range(5)]
    settings.set_values(template, {"layout": {"slots": slots[:4]}})
    code, _, error = drive(["ship", "-p", str(root)], tenant, capsys)
    assert code and "4 of 5 required navigation buttons" in error and "cannot reach 'Exceptions'" in error
    assert "Tell the user" in error and "fixed button" in error and "page navigator" in error
    assert "Detail" not in error and all(tool != "deploy_item" for tool, _ in tenant.calls)

    settings.set_values(template, {"layout": {"slots": slots[:1] if native else slots}})
    code, checked, err = drive(["check", "-p", str(root)], tenant, capsys)
    assert code == 0, err
    evidence = checked["report"]["navigation_check"]
    assert "visible pages (5)" in evidence and "Exceptions" in evidence and "Detail" not in evidence
    code, shipped, err = drive(["ship", "-p", str(root)], tenant, capsys)
    assert code == 0, err
    assert shipped["report"]["navigation_check"] == evidence and evidence in shipped["next"]

    definitions = published_tree(pbip.folder(root / "build", "report"), tmp_path) / "definition" / "pages"
    visible = {}
    for directory in definitions.iterdir():
        if directory.is_dir():
            page = json.loads((directory / "page.json").read_text())
            if page["displayName"] in pages:
                visible[page["displayName"]] = directory
    expected = [visible[name].name for name in pages]
    for directory in visible.values():
        visuals = sorted((json.loads(f.read_text()) for f in directory.glob("visuals/*/visual.json")), key=lambda v: v["position"]["tabOrder"])
        if native:
            assert [v["visual"]["visualType"] for v in visuals] == ["pageNavigator"]
        else:
            links = [v["visual"]["visualContainerObjects"]["visualLink"][0]["properties"] for v in visuals]
            assert [link["navigationSection"]["expr"]["Literal"]["Value"] for link in links] == [f"'{page_id}'" for page_id in expected]


def test_model_commands_are_refused_in_a_report_project(report_project):
    root, tenant = report_project
    for action in (
        lambda project, work: discover.run(project, work, log=lambda line: None),
        lambda project, work: edit.run(project, op="{set_measure: {name: x, expr: '1'}}"),
        lambda project, work: deployment.deploy_model(project, work),
        lambda project, work: deployment.deploy_all(project, work),
    ):
        with pytest.raises(ProjectError, match=f"report project: the semantic model is {ANALYTICS} / {BOUND_MODEL}"):
            replay(tenant, root, action)
    assert tenant.calls == []


def test_guide_for_a_report_project_replaces_the_model_sections(report_project):
    root, _ = report_project
    text = guide_cmd.run(str(root))
    assert "## Report project" in text and "## model.yaml" not in text and "## checks.yaml" not in text
    assert "## report.yaml" in text and "## The report template" in text and "## Workflow" in text
    assert "## model.yaml" in guide_cmd.run(section="model")


def test_query_quotes_spaced_table_names_of_the_referenced_model(report_project, monkeypatch):
    root, tenant = report_project
    sent = []
    tenant.query = lambda query: sent.append(query) or _rows(query)
    monkeypatch.setitem(TABLES[0], "Name", "Close Horizon")
    try:
        replay(tenant, root, lambda project, work: query_cmd.run(project, work, 'SUMMARIZECOLUMNS(Close Horizon[Horizon], "v", [Revenue])'), command="query")
    finally:
        monkeypatch.undo()
    assert any("'Close Horizon'[Horizon]" in q for q in sent)


def test_every_command_accepts_a_project_folder():
    from spotultra.cli import parser as cli_parser

    assert cli_parser.build().parse_args(["verify", "-p", "x"]).project == "x"
    assert cli_parser.build().parse_args(["sources", "-p", "x"]).project == "x"
    assert cli_parser.build().parse_args(["guide"]).project == "."


@pytest.mark.parametrize("previous_ship", [False, True])
def test_ship_cli_report_replacement_preserves_target_and_requires_approval(report_project, capsys, previous_ship):
    root, tenant = report_project
    if previous_ship:
        code, _, err = drive(["ship", "-p", str(root), "--from", "report"], tenant, capsys)
        assert code == 0, err
    tenant.calls.clear()
    replacement = "00000000-0000-4000-8000-0000000000dd"
    argv = ["ship", "-p", str(root), "--from", "report", "--replace", f"report={replacement}"]
    code, _, err = drive(argv, tenant, capsys)
    assert code == 2 and "did not author" in err
    assert not [tool for tool, _ in tenant.calls if tool == "deploy_item"]
    code, printed, err = drive([*argv, "--approved-by-user", "--authorized-by-user"], tenant, capsys)
    assert code == 0, err
    assert printed["report"]["id"] == replacement and printed["report"]["created"] is False
    assert [arguments["item"] for tool, arguments in tenant.calls if tool == "deploy_item"] == [replacement]
