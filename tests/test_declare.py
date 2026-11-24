import json
import textwrap

import pytest

from spotultra import config
from spotultra.commands.shared.publish import building, loading
from spotultra.core.model import declare, tmdl
from spotultra.core.project import load
from spotultra.errors import SpecError

SQL_PROJECT = "name: Shop\nworkspace: W\nsource: {template: sql, params: {Server: srv, Database: db}}\n"


def _project(project_dir, model: str, project: str = SQL_PROJECT, profile: list[dict] | None = None):
    (project_dir / "spotultra.yaml").write_text(project)
    (project_dir / "model.yaml").write_text(textwrap.dedent(model))
    if profile is not None:
        folder = project_dir / ".spotultra" / "discovery"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "profile.json").write_text(json.dumps({"tables": profile}))
    return load(project_dir)


ORDERS = """
name: Shop
tables:
  Orders:
    source: dbo.Orders
    columns:
      Order ID: {from: OrderID, type: int64, hidden: true}
      Customer: {}
      Ordered: {from: OrderDate, type: date, culture: en-GB, format: dd/MM/yyyy}
      Created: {from: CreatedAt, type: date, format: yyyy-MM-dd HH:mm:ss}
      Shipped At: {from: ShippedAt, type: datetime}
      Amount: {from: Amount, type: decimal, format: "\\\\$#,0.00"}
      Paid: {from: Paid, type: boolean}
      Status Code: {from: Status, folder: Codes}
      Status: {from: Status, labels: {NO: Norway, ON: Ontario, "010": Ten, 1: One, null: Nothing}, else: Other}
"""
PROFILE = [{"name": "dbo.Orders", "source": {"Name": "dbo.Orders", "Schema": "dbo", "Item": "Orders"}}]
CSV_PROJECT = "name: Shop\nworkspace: W\nsource: {template: adls-csv, params: {SourceUrl: u}}\n"
EXCEL_PROJECT = "name: Shop\nworkspace: W\nsource: {template: excel-online, params: {Url: u}}\n"
NAVIGATIONS = {
    "sql": (SQL_PROJECT, "dbo.Orders", PROFILE, ['Raw = Source{[Schema = "dbo", Item = "Orders"]}[Data],']),
    "csv": (CSV_PROJECT, "Orders", None, ["Raw = let", 'Source{[Name = "Orders"]}[Content]', "Csv.Document("]),
    "excel": (EXCEL_PROJECT, "{Name: Orders, Kind: Sheet}", None, ['Raw = Source{[Name = "Orders", Kind = "Sheet"]}[Data],']),
}
ON_EVERY_NAVIGATION = pytest.mark.parametrize("navigation", list(NAVIGATIONS))


def _texts() -> dict:
    return config.data("messages", "core", "model.yaml")


def _no_fold(*columns: str) -> list[str]:
    return [_texts()["column"]["no_fold"].format(table="Orders", column=column) for column in columns]


def _navigated(project_dir, navigation: str, model: str):
    project, source, profile, raw = NAVIGATIONS[navigation]
    built, warnings = loading.load_model(_project(project_dir, model.replace("source: dbo.Orders", f"source: {source}"), project, profile))
    m = built.table("Orders").m
    assert all(fragment in m for fragment in raw), m
    return built, warnings


def _steps(m: str) -> dict[str, str]:
    body = m.split("let\n", 1)[1].rsplit("\nin\n", 1)[0]
    return dict(line.strip().rstrip(",").split(" = ", 1) for line in body.split("\n") if line.startswith("    ") and not line.startswith("     "))


def test_source_table_resolves_list_columns_from_profile_and_injects_expressions(project_dir):
    model, warnings = loading.load_model(_project(project_dir, ORDERS, profile=PROFILE))
    orders = model.table("Orders")
    assert 'Raw = Source{[Schema = "dbo", Item = "Orders"]}[Data]' in orders.m
    assert list(model.expressions) == ["Server", "Database", "Source"] and model.expressions["Source"] == "Sql.Database(Server, Database)"
    assert warnings == _no_fold("Ordered", "Created")


ENTERED = """
name: Shop
tables:
  Region:
    m: 'let Source = Table.FromRows({{"North"}, {"South"}}, type table [Region = text]), #"Kept" = Table.SelectColumns(Source, {"Region"}) in #"Kept"'
    columns:
      Region: string
"""
READS = """
name: Shop
tables:
  Region:
    m: 'let Rows = Source{[Name = "regions"]}[Data], Kept = Table.SelectColumns(Rows, {"Region"}) in Kept'
    columns:
      Region: string
"""


@pytest.mark.parametrize("project", [SQL_PROJECT, CSV_PROJECT, EXCEL_PROJECT])
def test_an_m_table_that_names_its_own_step_source_gets_no_project_source(project_dir, project):
    model, _ = loading.load_model(_project(project_dir, ENTERED, project))
    assert model.expressions == {}


@pytest.mark.parametrize("project", [SQL_PROJECT, CSV_PROJECT, EXCEL_PROJECT])
def test_an_m_table_that_reads_the_project_source_gets_it_injected(project_dir, project):
    model, _ = loading.load_model(_project(project_dir, READS, project))
    assert "Source" in model.expressions


@ON_EVERY_NAVIGATION
def test_generated_m_selects_renames_and_types_in_folding_steps(project_dir, navigation):
    model, _ = _navigated(project_dir, navigation, ORDERS)
    m = model.table("Orders").m
    steps = _steps(m)
    assert list(steps) == ["Raw", "Kept", "Named", "Renamed", "Typed0", "Converted", "Selected"] and m.endswith("\nin\n    Selected")
    assert (
        steps["Kept"]
        == 'Table.SelectColumns(Raw, {"OrderID", "Customer", "OrderDate", "CreatedAt", "ShippedAt", "Amount", "Paid", "Status"}, MissingField.Error)'
    )
    assert steps["Named"].startswith('Table.RenameColumns(Kept, {{"OrderID", "__s0"}, {"Customer", "__s1"}, ') and '{"Status", "__s7"}})' in steps["Named"]
    assert steps["Renamed"] == (
        'Table.RenameColumns(Named, {{"__s0", "Order ID"}, {"__s1", "Customer"}, {"__s2", "Ordered"}, {"__s3", "Created"}, {"__s4", "Shipped At"}, '
        '{"__s5", "Amount"}, {"__s6", "Paid"}, {"__s7", "Status Code"}})'
    )
    assert steps["Typed0"] == (
        'Table.TransformColumnTypes(Renamed, {{"Order ID", Int64.Type}, {"Customer", type text}, {"Shipped At", type datetime}, '
        '{"Amount", Currency.Type}, {"Paid", type logical}, {"Status Code", type text}}, "en-US")'
    )
    ordered = declare.converter("date", "en-GB", "dd/MM/yyyy")
    created = declare.converter("date", "en-US", "yyyy-MM-dd HH:mm:ss")
    assert steps["Converted"] == f'Table.TransformColumns(Typed0, {{{{"Ordered", {ordered}, type date}}, {{"Created", {created}, type date}}}})'
    assert 'Date.FromText(v, [Format = "dd/MM/yyyy", Culture = "en-GB"])' in ordered and 'DateTime.FromText(v, [Format = "yyyy-MM-dd HH:mm:ss"' in created
    assert "Table.AddColumn" not in m and "ReplaceErrorValues" not in m and "Number.FromText" not in m and "List.Contains" not in m
    columns = {c.name: c for c in model.table("Orders").columns}
    assert columns["Amount"].format == "\\$#,0.00" and columns["Ordered"].format == "yyyy-mm-dd"
    assert columns["Order ID"].type == "int64" and columns["Order ID"].hidden


def test_labels_keep_keys_literal_and_handle_blank(project_dir):
    model, _ = loading.load_model(_project(project_dir, ORDERS, profile=PROFILE))
    columns = {c.name: c for c in model.table("Orders").columns}
    status = columns["Status"]
    assert status.sort_by == "Status Sort" and columns["Status Sort"].hidden and columns["Status Sort"].type == "int64"
    assert status.expr.startswith("VAR k = 'Orders'[Status Code] RETURN IF(ISBLANK(k), \"Other\", SWITCH(k, ")
    for literal in ('"NO", "Norway"', '"ON", "Ontario"', '"010", "Ten"', '"1", "One"', '"null", "Nothing"'):
        assert literal in status.expr
    assert columns["Status Sort"].expr.endswith('"null", 5, 6))')


def test_label_key_types_and_else_sort(project_dir):
    model = """
    name: Shop
    tables:
      Opp:
        source: Opp
        columns:
          Won Flag: {from: IsWon, type: int64, hidden: true}
          Outcome: {from: IsWon, labels: {1: Won, 0: Lost}, else: Open, else_sort: first}
          Pipeline: {from: IsWon, labels: {1: Closed, 0: Closed}, else: Open}
          Active: {from: Active, type: boolean}
          Active Label: {from: Active, labels: {true: Yes, false: No}}
    """
    project = _project(project_dir, model, "name: Shop\nworkspace: W\nsource: {template: adls-delta, params: {SourceUrl: u}}\n")
    built, _ = loading.load_model(project)
    columns = {c.name: c for c in built.table("Opp").columns}
    assert 'SWITCH(k, 1, "Won", 0, "Lost", "Open")' in columns["Outcome"].expr
    assert columns["Outcome Sort"].expr == "VAR k = 'Opp'[Won Flag] RETURN IF(ISBLANK(k), 1, SWITCH(k, 1, 2, 0, 3, 1))"
    assert columns["Pipeline Sort"].expr == "VAR k = 'Opp'[Won Flag] RETURN IF(ISBLANK(k), 2, SWITCH(k, 1, 1, 0, 1, 2))"
    assert columns["Active Label"].expr.endswith('IF(ISBLANK(k), BLANK(), SWITCH(k, TRUE(), "Yes", FALSE(), "No", "" & k))')
    assert columns["Active Label Sort"].expr.endswith('IF(ISBLANK(k), BLANK(), SWITCH(k, TRUE(), 1, FALSE(), 2, SWITCH("" & k, "Yes", 1, "No", 2, 3)))')


@ON_EVERY_NAVIGATION
def test_label_without_plain_column_adds_hidden_text_key(project_dir, navigation):
    model = """
    name: Shop
    tables:
      Orders:
        source: dbo.Orders
        columns:
          Outcome: {from: IsWon, labels: {1: Won, 0: Lost}, else: Open}
    """
    built, _ = _navigated(project_dir, navigation, model)
    columns = {c.name: c for c in built.table("Orders").columns}
    assert columns["IsWon"].hidden and columns["IsWon"].type == "string"
    assert 'SWITCH(k, "1", "Won", "0", "Lost", "Open")' in columns["Outcome"].expr
    steps = _steps(built.table("Orders").m)
    assert steps["Renamed"] == 'Table.RenameColumns(Named, {{"__s0", "IsWon"}})'
    assert steps["Typed0"] == 'Table.TransformColumnTypes(Renamed, {{"IsWon", type text}}, "en-US")'


def test_labels_in_m_table_use_an_existing_column(project_dir):
    path = project_dir / "model.yaml"
    path.write_text(
        path.read_text().replace(
            "      Segment: {type: string, sort_by: SegmentSort}", "      Segment: string\n      Segment Name: {from: Segment, labels: {A: Alpha}, else: Other}"
        )
    )
    model, _ = loading.load_model(load(project_dir))
    columns = {c.name: c for c in model.table("Customer").columns}
    assert columns["Segment Name"].expr.startswith("VAR k = 'Customer'[Segment]") and "Segment Name Sort" in columns


def test_mapping_source_for_list_column_templates(project_dir):
    model = """
    name: Book
    tables:
      Sales:
        source: {Name: Sales, Kind: Sheet}
        columns: {Region: string}
    """
    built, _ = loading.load_model(_project(project_dir, model, "name: Book\nworkspace: W\nsource: {template: excel-online, params: {Url: u}}\n"))
    assert 'Raw = Source{[Name = "Sales", Kind = "Sheet"]}[Data]' in built.table("Sales").m


def test_unknown_list_columns_point_to_discover(project_dir):
    with pytest.raises(SpecError) as e:
        loading.load_model(_project(project_dir, ORDERS))
    assert "model.yaml:5:5: table Orders: source 'dbo.Orders': the sql template also needs ['Item', 'Schema']" in str(e.value)
    assert "spotultra discover" in str(e.value)


def test_model_source_wins_with_warning(project_dir):
    model = ORDERS.replace("name: Shop\n", 'name: Shop\nexpressions:\n  Source: Sql.Database("other", "db")\n', 1)
    built, warnings = loading.load_model(_project(project_dir, model, profile=PROFILE))
    assert built.expressions == {"Source": 'Sql.Database("other", "db")'}
    assert warnings == [*_no_fold("Ordered", "Created"), "model.yaml defines its own Source expression, so spotultra.yaml's source is not injected"]


@ON_EVERY_NAVIGATION
def test_model_culture_reaches_tmdl(project_dir, navigation):
    model = ORDERS.replace("name: Shop\n", "name: Shop\nculture: de-DE\n", 1)
    built, _ = _navigated(project_dir, navigation, model)
    text = (tmdl.write(built, project_dir / "out") / "definition" / "model.tmdl").read_text()
    assert "\tculture: de-DE" in text and "\tsourceQueryCulture: de-DE" in text
    steps = _steps(built.table("Orders").m)
    assert "Typed1" not in steps and steps["Typed0"].endswith('{"Status Code", type text}}, "de-DE")')
    assert declare.converter("date", "de-DE", "yyyy-MM-dd HH:mm:ss") in steps["Converted"] and 'Culture = "en-GB"' in steps["Converted"]


@pytest.mark.parametrize(
    ("column", "message"),
    [
        ("Bad: {from: X, expr: '1'}", "cannot be combined"),
        ("Bad: {from: Status, labels: {a: b}, type: int64}", "is a text column"),
        ("Bad: {from: Status, labels: {}}", "must be a mapping"),
        ("Bad: {from: Status, labels: {a: }}", "needs a label"),
        ("Bad: {from: Status, labels: {a: b}, else_sort: middle}", "first or last"),
        ("Bad: {labels: {a: b}}", "needs `from:`"),
        ("Bad: {from: Missing2, labels: {x: y}, culture: fr-FR}", None),
    ],
)
def test_column_errors_are_located(project_dir, column, message):
    model = ORDERS + f"      {column}\n"
    if message is None:
        loading.load_model(_project(project_dir, model, profile=PROFILE))
        return
    with pytest.raises(SpecError, match=message) as e:
        loading.load_model(_project(project_dir, model, profile=PROFILE))
    assert str(e.value).startswith("model.yaml:")


def test_int_key_column_rejects_text_codes(project_dir):
    model = """
    name: Shop
    tables:
      Opp:
        source: Opp
        columns:
          Code: {from: C, type: int64}
          Label: {from: C, labels: {X1: bad}}
    """
    with pytest.raises(SpecError, match="label key 'X1' is not an integer"):
        loading.load_model(_project(project_dir, model, "name: Shop\nworkspace: W\nsource: {template: adls-delta, params: {SourceUrl: u}}\n"))


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ("  T: {m: x, source: y, columns: {A: string}}", "has `m`, `source`; keep exactly one of `m`, `source`, `entity`"),
        ("  T: {columns: {A: string}}", "needs one of `m` (Power Query), `source` (a table from spotultra.yaml's source), `entity`"),
        ("  T: {m: x, columns: {A: {type: string, culture: fr-FR}}}", "only a table with `source` takes `culture`"),
        ("  T: {m: x, columns: {A: {type: string, from: B}}}", "only a table with `source` or `entity` or `dax`, or a column with `labels:`, takes `from`"),
    ],
)
def test_table_level_errors(project_dir, table, message):
    with pytest.raises(SpecError, match=message.replace("(", r"\(").replace(")", r"\)")):
        loading.load_model(_project(project_dir, f"name: Shop\ntables:\n{table}\n", profile=PROFILE))


def test_source_without_project_source_is_an_error(project_dir):
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("  Order:\n    m:", "  Order:\n    source: Order\n    mx:"))
    with pytest.raises(SpecError, match="`source:` needs the project's source template"):
        loading.load_model(load(project_dir))


@pytest.mark.parametrize(
    ("kind", "culture", "fmt", "parse"),
    [
        ("date", "en-GB", "dd/MM/yyyy", 'DateTime.From(Date.FromText(v, [Format = "dd/MM/yyyy", Culture = "en-GB"]))'),
        ("date", "en-US", "yyyy-MM-dd HH:mm:ss", 'DateTime.FromText(v, [Format = "yyyy-MM-dd HH:mm:ss", Culture = "en-US"])'),
        ("datetime", "fr-FR", "dd/MM/yyyy HH:mm", 'DateTime.FromText(v, [Format = "dd/MM/yyyy HH:mm", Culture = "fr-FR"])'),
        (
            "datetime",
            "en-US",
            "yyyy-MM-dd'T'HH:mm:sszzz",
            "DateTimeZone.RemoveZone(DateTimeZone.ToUtc(DateTimeZone.FromText(v, [Format = \"yyyy-MM-dd'T'HH:mm:sszzz\"",
        ),
    ],
)
def test_converter_parses_formatted_dates_and_datetimes(kind, culture, fmt, parse):
    text = declare.converter(kind, culture, fmt)
    assert text.startswith("(x) => let ") and "if v = null then null else" in text and parse in text
    assert ("if v is date then v else DateTime.Date(" in text) == (kind == "date")


@pytest.mark.parametrize(
    ("project", "profile", "parameter"),
    [
        ("name: Logistics\nworkspace: W\nsource: {template: adls-parquet, params: {SourceUrl: u}}\n", None, "SourceUrl"),
        (
            "name: Logistics\nworkspace: W\nsource: {template: sql, params: {Server: srv, Database: db}}\n",
            [{"name": "Shipment", "source": {"Name": "Shipment", "Schema": "ops", "Item": "Shipment"}}],
            "Server",
        ),
    ],
)
def test_p1_sample_shape_builds_and_writes_tmdl(project_dir, project, profile, parameter):
    model = """
    name: Logistics
    tables:
      Shipment:
        desc: One row per shipment.
        source: Shipment
        columns:
          Shipment ID: {from: ShipmentID, type: int64, hidden: true}
          Reference: {from: ShipmentRef}
          Status Code: {from: ShipmentStatusCode, folder: Codes}
          Status: {from: ShipmentStatusCode, labels: {BKD: Booked, TRN: In Transit, DLV: Delivered, RTN: Returned}}
          Outcome: {from: IsOnTime, labels: {1: On Time, 0: Late}, else: Pending, else_sort: first}
          Declared Value: {from: DeclaredValue, type: double, format: "\\\\$#,0"}
          Promised Date: {from: PromisedDate, type: date, format: yyyy-MM-dd}
          Booked Date: {from: BookedAt, type: date, format: yyyy-MM-dd HH:mm:ss}
    measures:
      - {name: Pending Shipment Count, expr: "CALCULATE(COUNTROWS(Shipment), Shipment[Outcome] = \\"Pending\\")"}
    """
    built = building.build_model(_project(project_dir, model, project, profile))
    table = (project_dir / "build" / "Logistics.SemanticModel" / "definition" / "tables" / "Shipment.tmdl").read_text()
    assert built["tables"] == 2 and "sortByColumn: 'Status Sort'" in table and "column 'Outcome Sort'" in table
    assert "partition Shipment = m" in table and "Table.ReplaceErrorValues" not in table
    assert 'Typed0 = Table.TransformColumnTypes(Renamed, {{"Shipment ID", Int64.Type}, ' in table and "Converted = Table.TransformColumns(Typed0, " in table
    expressions = (project_dir / "build" / "Logistics.SemanticModel" / "definition" / "expressions.tmdl").read_text()
    assert f"expression {parameter} =" in expressions and "expression Source =" in expressions


DELTA_PROJECT = "name: Shop\nworkspace: W\nsource: {template: adls-delta, params: {SourceUrl: u}}\n"


def _labels_model(columns: str, table: str = "source: T") -> str:
    return f"""
    name: Shop
    tables:
      T:
        {table}
        columns:
{textwrap.indent(textwrap.dedent(columns), " " * 10)}
    """


@pytest.mark.parametrize(
    ("columns", "message"),
    [
        ("K: {type: int64}\nL: {from: K, labels: {8: a, 08: b}}", r"model.yaml:8:35: T\[L\]: label codes '8' and '08' are the same int64 value"),
        ("K: {type: double}\nL: {from: K, labels: {1.0: a, 1: b}}", r"model.yaml:8:37: .*'1.0' and '1' are the same double value"),
        ("K: {type: decimal}\nL: {from: K, labels: {1.5: a, 1.50000: b}}", r"'1.5' and '1.50000' are the same decimal value"),
        ("K: {type: boolean}\nL: {from: K, labels: {true: Yes, 1: Also}}", r"'true' and '1' are the same boolean value"),
        ("K: {}\nL: {from: K, labels: {Y: a, y: b}}", r"model.yaml:8:35: .*'Y' and 'y' differ only in case"),
        ("K: {type: int64}\nL: {from: K, labels: {99999999999999999999: a}}", r"model.yaml:8:29: .*outside the int64 range"),
        ("K: {type: int64}\nL: {from: K, labels: {١: a}}", "is not an integer"),
        ("K: {type: double}\nL: {from: K, labels: {nan: a}}", "not a finite number"),
        ("K: {type: double}\nL: {from: K, labels: {1e400: a}}", "not a finite number"),
        ("K: {type: double}\nL: {from: K, labels: {1_000: a}}", "not a finite number"),
        ("K: {type: decimal}\nL: {from: K, labels: {1.00001: a}}", "at most 4 decimal places"),
        ("K: {}\nL: {from: K, labels: {' ': a}}", "blank codes take `else`"),
        ("K: {}\nL: {from: K, labels: {A: [x, y]}}", "label for 'A' must be a single value"),
        ("K: {}\nL: {from: K, labels: {[a, b]: x}}", "a label code must be a single value"),
        ("K: {}\nL: {from: K, labels: {A: Open}, else: }", "`else` needs a single label"),
        ("K: {}\nL: {from: K, labels: {A: Open}, else: [x]}", "`else` needs a single label"),
    ],
)
def test_label_rules_are_located_at_the_key(project_dir, columns, message):
    with pytest.raises(SpecError, match=message):
        loading.load_model(_project(project_dir, _labels_model(columns), DELTA_PROJECT))


def test_text_keys_stay_raw_and_blank_keys_are_valid_on_m_tables(project_dir):
    built, _ = loading.load_model(_project(project_dir, _labels_model("K: {}\nL: {from: K, labels: {'Y ': a, '': b}}", "m: 'x'"), DELTA_PROJECT))
    expr = {c.name: c for c in built.table("T").columns}["L"].expr
    assert '"Y ", "a", "", "b"' in expr


def test_case_variant_labels_share_one_sort_number(project_dir):
    built, _ = loading.load_model(_project(project_dir, _labels_model("K: {}\nL: {from: K, labels: {A: Closed, B: closed}, else: CLOSED}"), DELTA_PROJECT))
    sort = {c.name: c for c in built.table("T").columns}["L Sort"].expr
    assert sort.endswith('IF(ISBLANK(k), 1, SWITCH(k, "A", 1, "B", 1, 1))')


@pytest.mark.parametrize(
    ("columns", "message"),
    [
        ("Status: {from: Status, labels: {A: Alpha}}", r"cycle \(Status -> Status\)"),
        ("A: {from: B, labels: {x: y}}\nB: {from: A, labels: {x: y}}", r"cycle \(A -> B -> A\)"),
    ],
)
def test_m_table_label_cycles_are_errors(project_dir, columns, message):
    with pytest.raises(SpecError, match=message):
        loading.load_model(_project(project_dir, _labels_model(columns, "m: 'x'"), DELTA_PROJECT))


def test_m_table_label_chains_are_valid(project_dir):
    model = _labels_model("Code: {}\nGroup: {from: Code, labels: {a: G1, b: G2}}\nBand: {from: Group, labels: {G1: Low, G2: High}}", "m: 'x'")
    built, _ = loading.load_model(_project(project_dir, model, DELTA_PROJECT))
    assert "'T'[Group]" in {c.name: c for c in built.table("T").columns}["Band"].expr


EVERY_TYPE = """
name: Shop
tables:
  Orders:
    source: dbo.Orders
    columns:
      Name: {}
      Count: {type: int64}
      Rate: {type: double}
      Price: {type: decimal}
      Day: {type: date}
      Moment: {type: datetime}
      Flag: {type: boolean}
"""


@ON_EVERY_NAVIGATION
def test_columns_without_format_are_typed_without_cleaning(project_dir, navigation):
    built, _ = _navigated(project_dir, navigation, EVERY_TYPE)
    m = built.table("Orders").m
    steps = _steps(m)
    assert list(steps) == ["Raw", "Kept", "Named", "Renamed", "Typed0", "Selected"]
    assert steps["Typed0"] == (
        'Table.TransformColumnTypes(Renamed, {{"Name", type text}, {"Count", Int64.Type}, {"Rate", type number}, {"Price", Currency.Type}, '
        '{"Day", type date}, {"Moment", type datetime}, {"Flag", type logical}}, "en-US")'
    )
    assert steps["Selected"] == 'Table.SelectColumns(Typed0, {"Name", "Count", "Rate", "Price", "Day", "Moment", "Flag"})'
    after_navigation = m.split("\n    Kept = ", 1)[1]
    assert not any(f in after_navigation for f in ("Text.Trim", "Text.Lower", "List.Contains", "null", "ToUtc", "Table.AddColumn", "ReplaceErrorValues"))


DERIVED = (
    ORDERS
    + """      Big: {m: '[Amount] > 100', type: boolean}
      Day: {m: 'Date.DayOfWeek([Ordered])', type: int64}
"""
)


@ON_EVERY_NAVIGATION
def test_derived_m_columns_follow_the_typing_and_conversion_steps(project_dir, navigation):
    model, warnings = _navigated(project_dir, navigation, DERIVED)
    m = model.table("Orders").m
    steps = _steps(m)
    assert list(steps)[-5:] == ["Typed0", "Converted", "D0", "D1", "Selected"] and m.endswith("\nin\n    Selected")
    assert steps["D0"] == 'Table.AddColumn(Converted, "Big", each [Amount] > 100, type logical)'
    assert steps["D1"] == 'Table.AddColumn(D0, "Day", each Date.DayOfWeek([Ordered]), Int64.Type)'
    assert steps["Selected"].startswith("Table.SelectColumns(D1, {") and steps["Selected"].endswith('"Status Code", "Big", "Day"})')
    assert "ReplaceErrorValues" not in m and "null}" not in m
    names = [c.name for c in model.table("Orders").columns]
    assert names.index("Big") < names.index("Day")
    assert not any(c.expr for c in model.table("Orders").columns if c.name in ("Big", "Day"))
    assert warnings == _no_fold("Ordered", "Created")


@pytest.mark.parametrize(
    ("column", "message"),
    [
        ("{m: '[Amount] > 1', from: Amount}", "`m:` cannot be combined with `from:` or `labels:`"),
        ("{m: '[Amount] > 1', expr: '1'}", "`expr` cannot be combined with `from:`, `labels:` or `m:`"),
        ("{m: ''}", "`m:` needs one Power Query expression"),
    ],
)
def test_derived_column_misuse_is_an_error(project_dir, column, message):
    with pytest.raises(SpecError, match=message):
        loading.load_model(_project(project_dir, ORDERS + f"      Bad: {column}\n", profile=PROFILE))


def test_m_column_only_in_source_tables(project_dir):
    spec = "name: Shop\ntables:\n  T:\n    m: '#table({\"A\"}, {{1}})'\n    columns:\n      A: int64\n      B: {m: '[A] + 1', type: int64}\n"
    with pytest.raises(SpecError, match=r"T\[B\]: only a table with `source` takes `m`"):
        loading.load_model(_project(project_dir, spec))


def _orders(columns: str, model: str = "") -> str:
    return f"name: Shop\n{model}tables:\n  Orders:\n    source: dbo.Orders\n    columns:\n{textwrap.indent(textwrap.dedent(columns).strip(), ' ' * 6)}\n"


@ON_EVERY_NAVIGATION
def test_source_column_feeding_several_model_columns_is_copied(project_dir, navigation):
    columns = """
    Order Date: {from: OrderDate, type: date}
    Amount: {type: double}
    Order Date Text: {from: OrderDate}
    Amount Exact: {from: Amount, type: decimal}
    Order Stamp: {from: OrderDate, type: datetime}
    """
    built, _ = _navigated(project_dir, navigation, _orders(columns))
    steps = _steps(built.table("Orders").m)
    assert list(steps) == ["Raw", "Kept", "Named", "Copied0", "Copied1", "Copied2", "Renamed", "Typed0", "Selected"]
    assert steps["Kept"] == 'Table.SelectColumns(Raw, {"OrderDate", "Amount"}, MissingField.Error)'
    assert steps["Named"] == 'Table.RenameColumns(Kept, {{"OrderDate", "__s0"}, {"Amount", "__s1"}})'
    assert steps["Copied0"] == 'Table.DuplicateColumn(Named, "__s0", "__s0_1")'
    assert steps["Copied1"] == 'Table.DuplicateColumn(Copied0, "__s0", "__s0_2")'
    assert steps["Copied2"] == 'Table.DuplicateColumn(Copied1, "__s1", "__s1_1")'
    assert steps["Renamed"] == (
        'Table.RenameColumns(Copied2, {{"__s0", "Order Date"}, {"__s1", "Amount"}, {"__s0_1", "Order Date Text"}, '
        '{"__s1_1", "Amount Exact"}, {"__s0_2", "Order Stamp"}})'
    )
    assert steps["Typed0"] == (
        'Table.TransformColumnTypes(Renamed, {{"Order Date", type date}, {"Amount", type number}, {"Order Date Text", type text}, '
        '{"Amount Exact", Currency.Type}, {"Order Stamp", type datetime}}, "en-US")'
    )
    assert steps["Selected"] == 'Table.SelectColumns(Typed0, {"Order Date", "Amount", "Order Date Text", "Amount Exact", "Order Stamp"})'


@ON_EVERY_NAVIGATION
def test_columns_in_two_cultures_get_one_typing_step_per_culture(project_dir, navigation):
    columns = """
    Amount: {type: decimal, culture: de-DE}
    Quantity: {type: int64}
    Price: {type: double, culture: de-DE}
    Region: {}
    Shipped: {type: date}
    """
    built, _ = _navigated(project_dir, navigation, _orders(columns, "culture: fr-FR\n"))
    steps = _steps(built.table("Orders").m)
    assert list(steps) == ["Raw", "Kept", "Named", "Renamed", "Typed0", "Typed1", "Selected"]
    assert steps["Typed0"] == 'Table.TransformColumnTypes(Renamed, {{"Amount", Currency.Type}, {"Price", type number}}, "de-DE")'
    assert steps["Typed1"] == 'Table.TransformColumnTypes(Typed0, {{"Quantity", Int64.Type}, {"Region", type text}, {"Shipped", type date}}, "fr-FR")'
    assert steps["Selected"] == 'Table.SelectColumns(Typed1, {"Amount", "Quantity", "Price", "Region", "Shipped"})'


@ON_EVERY_NAVIGATION
def test_format_column_keeps_its_conversion_after_the_typing_steps(project_dir, navigation):
    columns = """
    Order ID: {from: OrderID, type: int64}
    Ordered: {from: OrderDate, type: date, culture: en-GB, format: dd/MM/yyyy}
    Customer: {culture: nl-NL}
    Stamped: {from: StampedAt, type: datetime, format: "yyyy-MM-dd'T'HH:mm:sszzz"}
    Ordered On: {from: OrderDate, type: datetime}
    """
    built, _ = _navigated(project_dir, navigation, _orders(columns))
    steps = _steps(built.table("Orders").m)
    assert list(steps) == ["Raw", "Kept", "Named", "Copied0", "Renamed", "Typed0", "Typed1", "Converted", "Selected"]
    assert steps["Typed0"] == 'Table.TransformColumnTypes(Renamed, {{"Order ID", Int64.Type}, {"Ordered On", type datetime}}, "en-US")'
    assert steps["Typed1"] == 'Table.TransformColumnTypes(Typed0, {{"Customer", type text}}, "nl-NL")'
    ordered = declare.converter("date", "en-GB", "dd/MM/yyyy")
    stamped = declare.converter("datetime", "en-US", "yyyy-MM-dd'T'HH:mm:sszzz")
    assert steps["Converted"] == f'Table.TransformColumns(Typed1, {{{{"Ordered", {ordered}, type date}}, {{"Stamped", {stamped}, type datetime}}}})'
    assert steps["Selected"] == 'Table.SelectColumns(Converted, {"Order ID", "Ordered", "Customer", "Stamped", "Ordered On"})'
    assert '"Ordered", ' not in steps["Typed0"] + steps["Typed1"] and '"Stamped", ' not in steps["Typed0"] + steps["Typed1"]


@ON_EVERY_NAVIGATION
def test_derived_m_column_follows_the_typing_step(project_dir, navigation):
    columns = """
    Amount: {type: decimal}
    Quantity: {type: int64, culture: de-DE}
    Line Total: {m: '[Amount] * [Quantity]', type: decimal}
    Large: {m: '[Line Total] > 1000', type: boolean}
    """
    built, _ = _navigated(project_dir, navigation, _orders(columns))
    steps = _steps(built.table("Orders").m)
    assert list(steps) == ["Raw", "Kept", "Named", "Renamed", "Typed0", "Typed1", "D0", "D1", "Selected"]
    assert steps["Kept"] == 'Table.SelectColumns(Raw, {"Amount", "Quantity"}, MissingField.Error)'
    assert steps["D0"] == 'Table.AddColumn(Typed1, "Line Total", each [Amount] * [Quantity], Currency.Type)'
    assert steps["D1"] == 'Table.AddColumn(D0, "Large", each [Line Total] > 1000, type logical)'
    assert steps["Selected"] == 'Table.SelectColumns(D1, {"Amount", "Quantity", "Line Total", "Large"})'


@ON_EVERY_NAVIGATION
def test_no_error_replacement_anywhere(project_dir, navigation):
    columns = """
    Order ID: {from: OrderID, type: int64, strict: true}
    Ordered: {from: OrderDate, type: date, culture: en-GB, format: dd/MM/yyyy}
    Ordered Strict: {from: OrderDate, type: date, format: dd/MM/yyyy, strict: true}
    Amount: {type: decimal, culture: de-DE}
    Status: {from: Status, labels: {A: Active, C: Closed}, else: Other}
    Big: {m: '[Amount] > 100', type: boolean}
    Day: {m: 'Date.DayOfWeek([Ordered])', type: int64, strict: true}
    """
    built, warnings = _navigated(project_dir, navigation, _orders(columns))
    lenient, lenient_warnings = _navigated(project_dir, navigation, _orders(columns.replace(", strict: true", "")))
    assert built.table("Orders").m == lenient.table("Orders").m
    strict = _texts()["table"]["strict"].format(table="Orders", columns=config.listed(["Order ID", "Ordered Strict", "Day"]))
    assert warnings == [strict, *_no_fold("Ordered", "Ordered Strict")] and lenient_warnings == _no_fold("Ordered", "Ordered Strict")
    assert list(_steps(built.table("Orders").m))[-1] == "Selected" and built.table("Orders").m.endswith("\nin\n    Selected")
    written = tmdl.write(built, project_dir / "out")
    assert not [p.name for p in written.rglob("*.tmdl") if "ReplaceErrorValues" in p.read_text()]
    assert all("ReplaceErrorValues" not in t.m for t in built.tables)
