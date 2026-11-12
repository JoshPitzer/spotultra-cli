import json
import textwrap

import pytest

from spotultra.commands.shared import publish
from spotultra.core.model import declare, tmdl
from spotultra.core.project import load
from spotultra.errors import SpecError

SQL_PROJECT = "name: Shop\nworkspace: W\nsource: {template: sql, params: {Server: srv, Database: db}}\n"


def _project(project_dir, model: str, project: str = SQL_PROJECT, profile: list[dict] | None = None):
    (project_dir / "spotultra.yaml").write_text(project)
    (project_dir / "model.yaml").write_text(textwrap.dedent(model))
    if profile is not None:
        folder = project_dir / ".spotultra" / "discovery"
        folder.mkdir(parents=True)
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
      Shipped At: {from: ShippedAt, type: datetime, strict: true}
      Amount: {from: Amount, type: decimal, format: "\\\\$#,0.00"}
      Paid: {from: Paid, type: boolean}
      Status Code: {from: Status, folder: Codes}
      Status: {from: Status, labels: {NO: Norway, ON: Ontario, "010": Ten, 1: One, null: Nothing}, else: Other}
"""
PROFILE = [{"name": "dbo.Orders", "source": {"Name": "dbo.Orders", "Schema": "dbo", "Item": "Orders"}}]


def test_source_table_resolves_list_columns_from_profile_and_injects_expressions(project_dir):
    model, warnings = publish.load_model(_project(project_dir, ORDERS, profile=PROFILE))
    orders = model.table("Orders")
    assert 'Raw = Source{[Schema = "dbo", Item = "Orders"]}[Data]' in orders.m
    assert list(model.expressions) == ["Server", "Database", "Source"] and model.expressions["Source"] == "Sql.Database(Server, Database)"
    assert warnings == []


def test_generated_m_selects_renames_types_and_cleans(project_dir):
    model, _ = publish.load_model(_project(project_dir, ORDERS, profile=PROFILE))
    m = model.table("Orders").m
    assert 'Table.SelectColumns(Raw, {"OrderID", "Customer", "OrderDate", "CreatedAt", "ShippedAt", "Amount", "Paid", "Status"}, MissingField.Error)' in m
    assert '"Ordered", each' in m and 'Date.FromText(v, [Format = "dd/MM/yyyy", Culture = "en-GB"])' in m
    assert "DateTime.Date(if v is datetimezone" in m and 'DateTime.FromText(v, [Format = "yyyy-MM-dd HH:mm:ss", Culture = "en-US"])' in m
    assert "DateTimeZone.RemoveZone(DateTimeZone.ToUtc(v))" in m
    assert 'if x is text and Text.Trim(x) = "" then null else x' in m
    assert '"Amount", each' in m and "Currency.From(Number.FromText(v, " in m and m.count("Currency.Type") == 1
    assert "Table.ReplaceErrorValues(Selected, {" in m and '{"Shipped At", null}' not in m and '{"Ordered", null}' in m
    columns = {c.name: c for c in model.table("Orders").columns}
    assert columns["Amount"].format == "\\$#,0.00" and columns["Ordered"].format == "yyyy-mm-dd"
    assert columns["Order ID"].type == "int64" and columns["Order ID"].hidden


def test_labels_keep_keys_literal_and_handle_blank(project_dir):
    model, _ = publish.load_model(_project(project_dir, ORDERS, profile=PROFILE))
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
    built, _ = publish.load_model(project)
    columns = {c.name: c for c in built.table("Opp").columns}
    assert 'SWITCH(k, 1, "Won", 0, "Lost", "Open")' in columns["Outcome"].expr
    assert columns["Outcome Sort"].expr == "VAR k = 'Opp'[Won Flag] RETURN IF(ISBLANK(k), 1, SWITCH(k, 1, 2, 0, 3, 1))"
    assert columns["Pipeline Sort"].expr == "VAR k = 'Opp'[Won Flag] RETURN IF(ISBLANK(k), 2, SWITCH(k, 1, 1, 0, 1, 2))"
    assert columns["Active Label"].expr.endswith('IF(ISBLANK(k), BLANK(), SWITCH(k, TRUE(), "Yes", FALSE(), "No", "" & k))')
    assert columns["Active Label Sort"].expr.endswith('IF(ISBLANK(k), BLANK(), SWITCH(k, TRUE(), 1, FALSE(), 2, SWITCH("" & k, "Yes", 1, "No", 2, 3)))')


def test_label_without_plain_column_adds_hidden_text_key(project_dir):
    model = """
    name: Shop
    tables:
      Opp:
        source: Opp
        columns:
          Outcome: {from: IsWon, labels: {1: Won, 0: Lost}, else: Open}
    """
    built, _ = publish.load_model(_project(project_dir, model, "name: Shop\nworkspace: W\nsource: {template: adls-delta, params: {SourceUrl: u}}\n"))
    columns = {c.name: c for c in built.table("Opp").columns}
    assert columns["IsWon"].hidden and columns["IsWon"].type == "string"
    assert 'SWITCH(k, "1", "Won", "0", "Lost", "Open")' in columns["Outcome"].expr
    assert '"IsWon", each' in built.table("Opp").m


def test_labels_in_m_table_use_an_existing_column(project_dir):
    path = project_dir / "model.yaml"
    path.write_text(
        path.read_text().replace(
            "      Segment: {type: string, sort_by: SegmentSort}", "      Segment: string\n      Segment Name: {from: Segment, labels: {A: Alpha}, else: Other}"
        )
    )
    model, _ = publish.load_model(load(project_dir))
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
    built, _ = publish.load_model(_project(project_dir, model, "name: Book\nworkspace: W\nsource: {template: excel-online, params: {Url: u}}\n"))
    assert 'Raw = Source{[Name = "Sales", Kind = "Sheet"]}[Data]' in built.table("Sales").m


def test_unknown_list_columns_point_to_discover(project_dir):
    with pytest.raises(SpecError) as e:
        publish.load_model(_project(project_dir, ORDERS))
    assert "model.yaml:5:5: table Orders: source 'dbo.Orders': the sql template also needs ['Item', 'Schema']" in str(e.value)
    assert "spotultra discover" in str(e.value)


def test_model_source_wins_with_warning(project_dir):
    model = ORDERS.replace("name: Shop\n", 'name: Shop\nexpressions:\n  Source: Sql.Database("other", "db")\n', 1)
    built, warnings = publish.load_model(_project(project_dir, model, profile=PROFILE))
    assert built.expressions == {"Source": 'Sql.Database("other", "db")'}
    assert warnings == ["model.yaml defines its own Source expression, so spotultra.yaml's source is not injected"]


def test_model_culture_reaches_tmdl(project_dir):
    model = ORDERS.replace("name: Shop\n", "name: Shop\nculture: de-DE\n", 1)
    built, _ = publish.load_model(_project(project_dir, model, profile=PROFILE))
    text = (tmdl.write(built, project_dir / "out") / "definition" / "model.tmdl").read_text()
    assert "\tculture: de-DE" in text and "\tsourceQueryCulture: de-DE" in text
    assert 'Culture = "de-DE"' in built.table("Orders").m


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
        publish.load_model(_project(project_dir, model, profile=PROFILE))
        return
    with pytest.raises(SpecError, match=message) as e:
        publish.load_model(_project(project_dir, model, profile=PROFILE))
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
        publish.load_model(_project(project_dir, model, "name: Shop\nworkspace: W\nsource: {template: adls-delta, params: {SourceUrl: u}}\n"))


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ("  T: {m: x, source: y, columns: {A: string}}", "either `m` or `source:`"),
        ("  T: {columns: {A: string}}", "needs `m` (Power Query) or `source:`"),
        ("  T: {m: x, columns: {A: {type: string, culture: fr-FR}}}", "apply only in tables with `source:`"),
        ("  T: {m: x, columns: {A: {type: string, from: B}}}", "`from:` applies only"),
    ],
)
def test_table_level_errors(project_dir, table, message):
    with pytest.raises(SpecError, match=message.replace("(", r"\(").replace(")", r"\)")):
        publish.load_model(_project(project_dir, f"name: Shop\ntables:\n{table}\n", profile=PROFILE))


def test_source_without_project_source_is_an_error(project_dir):
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("  Order:\n    m:", "  Order:\n    source: Order\n    mx:"))
    with pytest.raises(SpecError, match="`source:` needs the project's source template"):
        publish.load_model(load(project_dir))


def test_converters_cover_every_type():
    for kind in declare.M_TYPES:
        text = declare.converter(kind, "en-US", None)
        assert text.startswith("(x) => let ") and "if v = null then null else" in text
    assert "DateTimeZone.FromText(v, [Format" in declare.converter("datetime", "en-US", "yyyy-MM-dd'T'HH:mm:sszzz")


def test_p1_sample_shape_builds_and_writes_tmdl(project_dir):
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
    project = _project(project_dir, model, "name: Logistics\nworkspace: W\nsource: {template: adls-parquet, params: {SourceUrl: u}}\n")
    built = publish.build_model(project)
    table = (project_dir / "build" / "Logistics.SemanticModel" / "definition" / "tables" / "Shipment.tmdl").read_text()
    assert built["tables"] == 2 and "sortByColumn: 'Status Sort'" in table and "column 'Outcome Sort'" in table
    assert "partition Shipment = m" in table and "Table.ReplaceErrorValues" in table
    expressions = (project_dir / "build" / "Logistics.SemanticModel" / "definition" / "expressions.tmdl").read_text()
    assert "expression SourceUrl =" in expressions and "expression Source =" in expressions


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
        publish.load_model(_project(project_dir, _labels_model(columns), DELTA_PROJECT))


def test_text_keys_stay_raw_and_blank_keys_are_valid_on_m_tables(project_dir):
    built, _ = publish.load_model(_project(project_dir, _labels_model("K: {}\nL: {from: K, labels: {'Y ': a, '': b}}", "m: 'x'"), DELTA_PROJECT))
    expr = {c.name: c for c in built.table("T").columns}["L"].expr
    assert '"Y ", "a", "", "b"' in expr


def test_case_variant_labels_share_one_sort_number(project_dir):
    built, _ = publish.load_model(_project(project_dir, _labels_model("K: {}\nL: {from: K, labels: {A: Closed, B: closed}, else: CLOSED}"), DELTA_PROJECT))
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
        publish.load_model(_project(project_dir, _labels_model(columns, "m: 'x'"), DELTA_PROJECT))


def test_m_table_label_chains_are_valid(project_dir):
    model = _labels_model("Code: {}\nGroup: {from: Code, labels: {a: G1, b: G2}}\nBand: {from: Group, labels: {G1: Low, G2: High}}", "m: 'x'")
    built, _ = publish.load_model(_project(project_dir, model, DELTA_PROJECT))
    assert "'T'[Group]" in {c.name: c for c in built.table("T").columns}["Band"].expr


@pytest.mark.parametrize("kind", ["int64", "double", "decimal", "date", "datetime", "boolean"])
def test_conversions_trim_text_before_parsing(kind):
    assert "Text.Trim(x) else x" in declare.converter(kind, "en-US", None)


def test_text_columns_keep_their_spaces():
    assert "else Text.From(v, " in declare.converter("string", "en-US", None) and "Text.Trim(x) else x" not in declare.converter("string", "en-US", None)


DERIVED = (
    ORDERS
    + """      Big: {m: '[Amount] > 100', type: boolean}
      Day: {m: 'Date.DayOfWeek([Ordered])', type: int64, strict: true}
"""
)


def test_derived_m_columns_follow_the_typed_columns_and_clean_unless_strict(project_dir):
    model, warnings = publish.load_model(_project(project_dir, DERIVED, profile=PROFILE))
    m = model.table("Orders").m
    assert 'D0 = Table.AddColumn(C7, "Big", each [Amount] > 100, type logical)' in m
    assert 'D1 = Table.AddColumn(D0, "Day", each Date.DayOfWeek([Ordered]), Int64.Type)' in m
    assert '"Status Code", "Big", "Day"})' in m and '{"Big", null}' in m and '{"Day", null}' not in m
    names = [c.name for c in model.table("Orders").columns]
    assert names.index("Big") < names.index("Day")
    assert not any(c.expr for c in model.table("Orders").columns if c.name in ("Big", "Day"))
    assert warnings == []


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
        publish.load_model(_project(project_dir, ORDERS + f"      Bad: {column}\n", profile=PROFILE))


def test_m_column_only_in_source_tables(project_dir):
    spec = "name: Shop\ntables:\n  T:\n    m: '#table({\"A\"}, {{1}})'\n    columns:\n      A: int64\n      B: {m: '[A] + 1', type: int64}\n"
    with pytest.raises(SpecError, match=r"\['m'\] apply only in tables with `source:`"):
        publish.load_model(_project(project_dir, spec))
