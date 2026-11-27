import copy
import json

import pytest
from visual_test_support import template_rules

from spotultra import config, datafiles
from spotultra.cli import app
from spotultra.commands.develop import edit as edit_flow
from spotultra.commands.shared.session import opening
from spotultra.core import project, specyaml
from spotultra.core.model import edit, spec
from spotultra.core.model.editing import yaml_text as edit_yaml_text
from spotultra.errors import SpecError

BASE = {
    "name": "Fleet",
    "tables": {
        "Crew": {
            "source": "Crew",
            "columns": {
                "UserID": {"from": "UserID", "type": "int64", "hidden": True},
                "Login": {"type": "string"},
                "Team": {"type": "string", "sort_by": "Team Order"},
                "Team Order": "int64 hidden",
                "Seats": {"type": "int64", "expr": "COUNTROWS(RELATEDTABLE(Voyage)) + [Team Order]"},
            },
        },
        "Voyage": {
            "source": "Voyage",
            "columns": {
                "OwnerID": {"type": "int64", "hidden": True},
                "Docked": {"type": "boolean"},
                "Rank": {"type": "int64", "expr": "COUNTROWS(FILTER(Crew, Crew[Team Order] < 3)) + [Team Order]"},
                "Departed": "date",
            },
            "measures": [{"name": "Open", "expr": "COUNTROWS(Voyage)"}],
        },
        "Calendar": {
            "m": "let\n    S = 1\nin\n    S",
            "columns": {"Date": "date", "Month": {"type": "string", "sort_by": "Month Number"}, "Month Number": "int64"},
        },
    },
    "measures": [
        {
            "name": "Users",
            "expr": "COUNTROWS(Crew) + DISTINCTCOUNT('Crew'[Login]) + CALCULATE(COUNTROWS(Voyage), Crew[Login] <> \"Crew[Login]\")",
        },
        {"name": "On-Time Rate", "expr": "BLANK()", "format": "0.0%"},
    ],
    "relationships": ["Voyage[OwnerID] -> Crew[UserID]", "Voyage[Departed] -> Calendar[Date] inactive"],
}


def _apply(*operations, model=BASE):
    return edit.apply(model, list(operations))


def test_apply_is_pure_and_reports_one_line_per_operation():
    before = copy.deepcopy(BASE)
    out, changes = _apply({"set": {"culture": "en-GB"}}, {"set_expression": {"name": "Root", "m": '"x"'}})
    assert before == BASE and out["culture"] == "en-GB" and out["expressions"] == {"Root": '"x"'}
    assert changes == ["1 set: culture = en-GB", "2 set_expression: Root: added"]


def test_rename_table_rewrites_keys_relationships_and_every_dax_form():
    out, changes = _apply({"rename_table": {"from": "Crew", "to": "Crew Member"}})
    assert list(out["tables"]) == ["Crew Member", "Voyage", "Calendar"]
    assert out["relationships"] == ["Voyage[OwnerID] -> Crew Member[UserID]", "Voyage[Departed] -> Calendar[Date] inactive"]
    users = out["measures"][0]["expr"]
    assert users == "COUNTROWS('Crew Member') + DISTINCTCOUNT('Crew Member'[Login]) + CALCULATE(COUNTROWS(Voyage), 'Crew Member'[Login] <> \"Crew[Login]\")"
    assert out["tables"]["Voyage"]["columns"]["Rank"]["expr"].startswith("COUNTROWS(FILTER('Crew Member', 'Crew Member'[Team Order] < 3))")
    assert out["tables"]["Crew Member"]["columns"]["Team"]["sort_by"] == "Team Order"
    assert changes == ["1 rename_table: Crew -> Crew Member (relationships: 1, expressions: 2)"]
    again, _ = _apply({"rename_table": {"from": "Crew Member", "to": "Owner"}}, model=out)
    assert again["measures"][0]["expr"].startswith("COUNTROWS('Owner') + DISTINCTCOUNT('Owner'[Login])")
    assert again["relationships"][0] == "Voyage[OwnerID] -> Owner[UserID]"
    spaced = {**BASE, "tables": {**BASE["tables"]}, "measures": [{"name": "M", "expr": "COUNTROWS(Crew Member) + SUM(Crew Member[Seats])"}]}
    spaced["tables"]["Crew Member"] = spaced["tables"].pop("Crew")
    assert _apply({"rename_table": {"from": "Crew Member", "to": "Owner"}}, model=spaced)[0]["measures"][0]["expr"] == "COUNTROWS(Owner) + SUM(Owner[Seats])"


def test_rename_table_leaves_variables_functions_and_strings_alone():
    model = {
        "name": "M",
        "tables": {"Date": {"m": "x", "columns": {"Date": "date"}}},
        "measures": [{"name": "N", "expr": "VAR Date = DATE(2020, 1, 1) RETURN COUNTROWS(Date) + Date"}],
    }
    out, _ = _apply({"rename_table": {"from": "Date", "to": "Calendar"}}, model=model)
    assert out["measures"][0]["expr"] == "VAR Date = DATE(2020, 1, 1) RETURN COUNTROWS(Date) + Date"
    plain = {**model, "measures": [{"name": "N", "expr": "COUNTROWS(Date) + MAX(Date[Date]) + YEAR(TODAY()) // Date[Date]"}]}
    out, _ = _apply({"rename_table": {"from": "Date", "to": "Calendar"}}, model=plain)
    assert out["measures"][0]["expr"] == "COUNTROWS(Calendar) + MAX(Calendar[Date]) + YEAR(TODAY()) // Date[Date]"


def test_rename_column_rewrites_dax_sort_by_relationships_and_keeps_the_source_column():
    out, changes = _apply(
        {"rename_column": {"table": "Crew", "from": "Team Order", "to": "Team Rank"}},
        {"rename_column": {"table": "Crew", "from": "UserID", "to": "User ID"}},
    )
    columns = out["tables"]["Crew"]["columns"]
    assert list(columns) == ["User ID", "Login", "Team", "Team Rank", "Seats"]
    assert columns["Team Rank"] == {"from": "Team Order", "type": "int64", "hidden": True} and columns["Team"]["sort_by"] == "Team Rank"
    assert columns["Seats"]["expr"] == "COUNTROWS(RELATEDTABLE(Voyage)) + [Team Rank]"
    assert out["tables"]["Voyage"]["columns"]["Rank"]["expr"] == "COUNTROWS(FILTER(Crew, Crew[Team Rank] < 3)) + [Team Order]"
    assert columns["User ID"] == {"from": "UserID", "type": "int64", "hidden": True}
    assert out["relationships"][0] == "Voyage[OwnerID] -> Crew[User ID]"
    assert changes[0] == "1 rename_column: Crew[Team Order] -> Crew[Team Rank] (expressions: 2, column references: 1); from: Team Order keeps the source column"


def test_rename_column_in_an_m_table_renames_it_in_the_m():
    out, changes = _apply({"rename_column": {"table": "Calendar", "from": "Month Number", "to": "Month No"}})
    table = out["tables"]["Calendar"]
    assert table["columns"]["Month"]["sort_by"] == "Month No" and "Month No" in table["columns"]
    assert table["m"].endswith('Table.RenameColumns(Renamed, {{"Month Number", "Month No"}})') and "S = 1" in table["m"]
    assert changes[0].endswith("the table's M renames the column")


def test_set_measure_adds_or_replaces_the_keys_given():
    out, changes = _apply(
        {"set_measure": {"name": "On-Time Rate", "expr": "DIVIDE(1, 2)", "folder": "Ops"}},
        {"set_measure": {"name": "Legs", "expr": "COUNTROWS(Voyage)", "format": "#,0"}},
        {"set_measure": {"name": "open", "desc": "Open legs."}},
    )
    assert out["measures"][1] == {"name": "On-Time Rate", "expr": "DIVIDE(1, 2)", "format": "0.0%", "folder": "Ops"}
    assert out["measures"][2] == {"name": "Legs", "expr": "COUNTROWS(Voyage)", "format": "#,0"}
    assert out["tables"]["Voyage"]["measures"][0] == {"name": "Open", "expr": "COUNTROWS(Voyage)", "desc": "Open legs."}
    assert changes == ["1 set_measure: On-Time Rate: set expr, folder", "2 set_measure: Legs: added", "3 set_measure: Open: set desc"]


def test_set_and_unset_column_keys():
    out, changes = _apply(
        {"set_column": {"table": "Voyage", "column": "Docked", "hidden": True, "folder": "Flags"}},
        {"set_column": {"table": "Crew", "column": "Team Order", "folder": "Sort"}},
        {"unset_column": {"table": "Voyage", "column": "Docked", "keys": ["folder", "format"]}},
    )
    assert out["tables"]["Voyage"]["columns"]["Docked"] == {"type": "boolean", "hidden": True}
    assert out["tables"]["Crew"]["columns"]["Team Order"] == {"type": "int64", "hidden": True, "folder": "Sort"}
    assert changes[2] == "3 unset_column: Voyage[Docked]: removed folder (not set: format)"


def test_put_column_and_put_table_add_or_replace_whole_entries():
    out, changes = _apply(
        {"put_column": {"table": "Voyage", "column": "Age", "type": "int64", "expr": "1"}},
        {"put_column": {"table": "Voyage", "column": "docked", "type": "string"}},
        {"put_table": {"name": "Band", "m": "x", "columns": {"Band": "string"}}},
        {"put_table": {"name": "Calendar", "m": "y", "columns": {"Date": "date"}}},
    )
    columns = out["tables"]["Voyage"]["columns"]
    assert list(columns) == ["OwnerID", "docked", "Rank", "Departed", "Age"] and columns["docked"] == {"type": "string"}
    assert list(out["tables"]) == ["Crew", "Voyage", "Calendar", "Band"] and out["tables"]["Calendar"] == {"m": "y", "columns": {"Date": "date"}}
    assert changes == [
        "1 put_column: Voyage[Age]: added",
        "2 put_column: Voyage[docked]: replaced",
        "3 put_table: Band: added",
        "4 put_table: Calendar: replaced",
    ]


def test_remove_drops_tables_columns_measures_and_their_relationships():
    out, changes = _apply({"remove": {"table": "Calendar"}}, {"remove": {"table": "Voyage", "column": "OwnerID"}}, {"remove": {"measure": "On-Time Rate"}})
    assert list(out["tables"]) == ["Crew", "Voyage"] and "OwnerID" not in out["tables"]["Voyage"]["columns"]
    assert out["relationships"] == [] and [m["name"] for m in out["measures"]] == ["Users"]
    assert changes == [
        "1 remove: table Calendar: removed (relationships: 1)",
        "2 remove: column Voyage[OwnerID]: removed (relationships: 1)",
        "3 remove: measure On-Time Rate: removed",
    ]


def test_relationship_operations():
    out, changes = _apply(
        {"activate": "Voyage[Departed] -> Calendar[Date]"},
        {"deactivate": "voyage[ownerid] -> crew[userid]"},
        {"add_relationship": "Crew[Login] -> Voyage[Docked] inactive"},
        {"remove_relationship": "Crew[Login] -> Voyage[Docked]"},
    )
    assert out["relationships"] == ["Voyage[OwnerID] -> Crew[UserID] inactive", "Voyage[Departed] -> Calendar[Date]"]
    assert (
        changes[0] == "1 activate: Voyage[Departed] -> Calendar[Date]" and changes[3] == "4 remove_relationship: removed Crew[Login] -> Voyage[Docked] inactive"
    )
    with pytest.raises(SpecError, match=r"operation 1 \(activate\): no relationship 'A\[x\] -> B\[y\]'"):
        _apply({"activate": "A[x] -> B[y]"})
    with pytest.raises(SpecError, match=r"operation 2 \(add_relationship\): .* exists; use activate or deactivate"):
        _apply({"set": {"name": "N"}}, {"add_relationship": "Voyage[Departed] -> Calendar[Date]"})
    with pytest.raises(SpecError, match=r"operation 1 \(deactivate\): 'A -> B': write"):
        _apply({"deactivate": "A -> B"})


@pytest.mark.parametrize(
    ("operation", "message"),
    [
        ({"rename": {"from": "A"}}, r"operation 2: unknown operation 'rename'; operations: rename_table, rename_column"),
        ({"rename_table": {"from": "Nope", "to": "X"}}, r"operation 2 \(rename_table\): no table 'Nope'; tables: Crew, Voyage, Calendar"),
        ({"rename_table": {"from": "Crew", "to": "voyage"}}, r"operation 2 \(rename_table\): a table named 'Voyage' exists"),
        ({"rename_column": {"table": "Crew", "from": "Nope", "to": "X"}}, r"operation 2 \(rename_column\): no column of Crew 'Nope'"),
        ({"remove": {"measure": "Nope"}}, r"operation 2 \(remove\): no measure 'Nope'"),
        ({"set_measure": {"name": "Nope"}}, r"operation 2 \(set_measure\): no measure 'Nope'; a new measure needs expr"),
        ({"set_column": {"table": "Crew", "column": "Login", "colour": "red"}}, r"operation 2 \(set_column\): unknown keys \['colour'\]"),
        ({"rename_table": {"from": "Crew"}}, r"operation 2 \(rename_table\): needs to"),
        ({"rename_table": "Crew", "set": {}}, r"operation 2: write one mapping"),
        ({"remove": {"column": "Login"}}, r"operation 2 \(remove\): give \{table\}, \{table, column\} or \{measure\}"),
    ],
)
def test_bad_operations_name_their_index(operation, message):
    with pytest.raises(SpecError, match=message):
        _apply({"set": {"name": "N"}}, operation)


def test_plain_keeps_text_values_as_written(tmp_path):
    path = tmp_path / "model.yaml"
    columns = "      C: {from: Code, labels: {NO: no, '010': yes}, format: 0}\n      Code: {type: string, hidden: true}\n"
    path.write_text("name: 010\ntables:\n  T:\n    m: x\n    columns:\n" + columns)
    loaded = edit_yaml_text.plain(specyaml.load(path))
    assert loaded["name"] == "010" and loaded["tables"]["T"]["columns"]["C"] == {"from": "Code", "labels": {"NO": "no", "010": "yes"}, "format": "0"}
    assert loaded["tables"]["T"]["columns"]["Code"]["hidden"] is True
    text = edit_yaml_text.text(loaded, ["# head"])
    assert text.startswith("# head\nname: '010'\n") and "      C: {from: Code, labels: {'NO': 'no', '010': 'yes'}, format: '0'}\n" in text
    assert edit_yaml_text.plain(specyaml.load(path, text)) == loaded


def _project(folder, model: dict | str):
    (folder / "model.yaml").write_text(model if isinstance(model, str) else edit_yaml_text.text(model, ["# inherited default tz: UTC"]))
    return project.load(folder)


def test_the_workflow_writes_the_valid_result_in_the_edit_layout(project_dir):
    found = opening.open_project(project_dir)
    edits = project_dir / "edits.yaml"
    edits.write_text(
        "- {rename_table: {from: Order, to: Sales Order}}\n"
        "- {rename_column: {table: Customer, from: Segment, to: Customer Segment}}\n"
        '- {set_measure: {name: Orders, expr: "COUNTROWS(\'Sales Order\')", format: "#,0"}}\n'
    )
    text = edit_flow.run(found, str(edits))
    assert text.splitlines() == [
        "1 rename_table: Order -> Sales Order (relationships: 1, expressions: 2)",
        "2 rename_column: Customer[Segment] -> Customer[Customer Segment]; the table's M renames the column",
        "3 set_measure: Orders: set expr, format",
        f"wrote {project_dir / 'model.yaml'}",
        "check: ok",
    ]
    written = (project_dir / "model.yaml").read_text()
    assert written.startswith(config.data(*datafiles.MESSAGES_DEVELOP)["edit"]["header"] + "\nname: Shop\n")
    assert "      Customer Segment: {type: string, sort_by: SegmentSort}\n" in written and "- Sales Order[CustomerId] -> Customer[Id]\n" in written
    assert "- {name: Revenue, expr: 'SUM(''Sales Order''[Amount])', format: '\\$#,0', folder: Sales}\n" in written
    model, warnings = spec.load(project_dir / "model.yaml", rules=template_rules())
    assert warnings == [] and [t.name for t in model.tables][:2] == ["Customer", "Sales Order"]
    assert edit_flow.run(found, op="{set: {culture: en-GB}}").endswith("check: ok")
    assert (project_dir / "model.yaml").read_text().startswith(config.data(*datafiles.MESSAGES_DEVELOP)["edit"]["header"] + "\nname: Shop\nculture: en-GB\n")


def test_an_invalid_result_is_not_written_and_errors_name_the_operation(project_dir):
    found = opening.open_project(project_dir)
    before = (project_dir / "model.yaml").read_text()
    operations = '[{set: {culture: en-GB}}, {remove: {table: Order, column: Amount}}, {set_measure: {name: Bad, expr: "SUM(Nope[x])"}}]'
    with pytest.raises(SpecError) as failed:
        edit_flow.run(found, op=operations)
    assert (project_dir / "model.yaml").read_text() == before
    lines = str(failed.value).splitlines()
    assert "operation 2 (remove): measure 'Revenue': unknown column Order[Amount]" in lines
    assert "operation 3 (set_measure): measure 'Bad': unknown table 'Nope' in Nope[x]" in lines
    assert lines[-1] == f"{project_dir / 'model.yaml'} not written" and failed.value.partial["written"] is False


def test_the_cli_takes_one_inline_operation_and_returns_json(project_dir, capsys, monkeypatch):
    monkeypatch.setattr("sys.argv", ["spotultra"])
    app.main(["edit", "-p", str(project_dir), "--op", '{"rename_table": {"from": "Customer", "to": "Client"}}', "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["changes"] == ["1 rename_table: Customer -> Client (relationships: 1)"] and result["errors"] == [] and result["check"] == "ok"
    with pytest.raises(SystemExit) as stopped:
        app.main(["edit", "-p", str(project_dir), "--op", "{remove: {table: Order, column: Amount}}", "--json"])
    out = capsys.readouterr()
    assert stopped.value.code == 2 and json.loads(out.out)["errors"] == ["operation 1 (remove): measure 'Revenue': unknown column Order[Amount]"]
    with pytest.raises(SystemExit) as stopped:
        app.main(["edit", "-p", str(project_dir), "--op", "{nope: 1}"])
    assert stopped.value.code == 2 and "operation 1: unknown operation 'nope'" in capsys.readouterr().err
