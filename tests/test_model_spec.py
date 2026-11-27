from pathlib import Path

import pytest
from visual_test_support import template_rules

from spotultra.core import dax, settings
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.model import tmdl
from spotultra.errors import ProjectError, SpecError


def test_loads_model(project_dir):
    model, warnings = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    assert [t.name for t in model.tables] == ["Customer", "Order", "_Measures"]
    authored = {m.name: "_Measures" for m in model.table("_Measures").measures if m.zero_for is None}
    assert authored == {"Revenue": "_Measures", "Orders": "_Measures"}
    assert model.columns()[("Order", "Shipped")].format == "yyyy-mm-dd"
    assert warnings == []


def test_quotes_tables_in_dax(project_dir):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    exprs = {m.name: m.expr for m in model.table("_Measures").measures if m.zero_for is None}
    assert exprs == {"Revenue": "SUM('Order'[Amount])", "Orders": "COUNTROWS('Order')"}


def test_quote_tables_leaves_strings_and_columns():
    assert dax.quote_tables('[Order] + Order[x] & "Order)"', ["Order"]) == "[Order] + 'Order'[x] & \"Order)\""


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ("Order[CustomerId] -> Customer[Id]", None),
        ("Order[Missing] -> Customer[Id]", "relationship column not found"),
        ("Order[CustomerId] => Customer[Id]", "relationship"),
    ],
)
def test_relationship_validation(project_dir, patch, message):
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("Order[CustomerId] -> Customer[Id]", patch))
    if message is None:
        model_spec.load(path, rules=template_rules())
        return
    with pytest.raises(SpecError, match=message):
        model_spec.load(path, rules=template_rules())


def test_warns_on_plus_zero(project_dir):
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace('"COUNTROWS(Order)"', '"COUNTROWS(Order) + 0"'))
    _, warnings = model_spec.load(path, rules=template_rules())
    assert any("+ 0" in w for w in warnings)


def test_rejects_unknown_column_keys(project_dir):
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("sort_by: SegmentSort", "sortby: SegmentSort"))
    with pytest.raises(SpecError, match="unknown keys"):
        model_spec.load(path, rules=template_rules())


def test_writes_tmdl(project_dir, tmp_path):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=settings.rules(catalog_roots.catalog_root()))
    root = tmdl.write(model, tmp_path / "out")
    order = (root / "definition" / "tables" / "Order.tmdl").read_text()
    assert order.startswith("table Order\n")
    assert "\tcolumn Shipped\n\t\tdataType: dateTime\n\t\tformatString: yyyy-mm-dd" in order
    assert "\tpartition Order = m\n\t\tmode: import\n\t\tsource =\n\t\t\t\t#table" in order
    rel = (root / "definition" / "relationships.tmdl").read_text()
    assert "fromColumn: Order.CustomerId" in rel and "toColumn: Customer.Id" in rel
    assert "expression Root =" in (root / "definition" / "expressions.tmdl").read_text()


def test_row_level_calculated_column_warns_and_relationship_use_does_not(project_dir):
    path = project_dir / "model.yaml"
    text = path.read_text().replace("      Shipped: date\n", '      Shipped: date\n      Big: {type: boolean, expr: "Order[Amount] > 100"}\n')
    spend = '      Spend: {type: decimal, expr: "CALCULATE(SUM(Order[Amount]))"}\n'
    text = text.replace("      SegmentSort: int64 hidden\n", "      SegmentSort: int64 hidden\n" + spend)
    path.write_text(text)
    _, warnings = model_spec.load(path, rules=template_rules())
    row_level = [w for w in warnings if "use only their own row" in w]
    assert len(row_level) == 1 and row_level[0].endswith(":\nOrder[Big]") and "Customer[Spend]" not in row_level[0]


def test_relationships_accept_quoted_table_names(project_dir):
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("- Order[CustomerId] -> Customer[Id]", "- \"'Order'[CustomerId] -> 'Customer'[Id]\""))
    model, _ = model_spec.load(path, rules=template_rules())
    assert (model.relationships[0].from_table, model.relationships[0].to_table) == ("Order", "Customer")


RULES = {"card_zero": {"suffix": " (card)", "functions": ["countrows", "count", "distinctcount"]}}


def test_count_measures_get_hidden_card_companions(project_dir):
    model, _ = model_spec.load(project_dir / "model.yaml", rules={**template_rules(), **RULES})
    names = [m.name for m in model.table("_Measures").measures]
    assert names == ["Revenue", "Orders", "Orders (card)"]
    companion = model.table("_Measures").measures[-1]
    assert companion.hidden and companion.zero_for == "Orders" and companion.format is None
    assert companion.expr == "VAR _v = [Orders] RETURN IF(ISBLANK(_v), 0, _v)"


def test_companions_come_from_the_template_rules(project_dir):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    companions = {m.name: m.zero_for for m in model.table("_Measures").measures if m.zero_for is not None}
    assert companions == {"Orders (card)": "Orders"}
    with pytest.raises(SpecError, match=r"rules\.yaml with its `model` section"):
        model_spec.load(project_dir / "model.yaml")


def test_companion_name_collision_names_the_authored_measure(project_dir):
    path = project_dir / "model.yaml"
    path.write_text(
        path.read_text().replace(
            '  - {name: Orders, expr: "COUNTROWS(Order)"}', '  - {name: Orders, expr: "COUNTROWS(Order)"}\n  - {name: Orders (card), expr: "1"}'
        )
    )
    with pytest.raises(SpecError, match="card companion of 'Orders', so rename"):
        model_spec.load(path, rules={**template_rules(), **RULES})


def test_companion_expression_round_trips_through_shape():
    from spotultra.core.model import declare, shape

    rows = [
        {"Name": "Orders (card)", "Table": "T", "Expression": declare.zero_display("Orders")},
        {"Name": "Orders", "Table": "T", "Expression": "COUNTROWS(T)"},
    ]
    model = shape.from_rows("M", [{"Name": "T"}], [], rows, [])
    assert {m.name: m.zero_for for m in model.table("T").measures} == {"Orders (card)": "Orders", "Orders": None}


def test_card_companions_are_found_by_the_template_suffix_when_the_shape_has_no_expression():
    from spotultra.core.model import shape
    from spotultra.core.report.fields import Fields

    rows = [
        {"Name": "Orders (card)", "Table": "T", "Expression": None, "IsHidden": True},
        {"Name": "Orders", "Table": "T", "Expression": None},
        {"Name": "Stray (card)", "Table": "T", "Expression": None, "IsHidden": True},
        {"Name": "Shown (card)", "Table": "T", "Expression": None},
        {"Name": "Shown", "Table": "T", "Expression": None},
    ]
    model = shape.from_rows("M", [{"Name": "T"}], [], rows, [])
    assert Fields(model).companions == {}
    assert Fields(model, " (card)").companions == {"Orders": "Orders (card)"}


def test_count_detection_follows_measure_references():
    from spotultra.core.model import declare
    from spotultra.core.model.semantic import Measure

    measures = [
        Measure("Account Count", "DISTINCTCOUNT(Account[Account ID])"),
        Measure("No Active", 'CALCULATE([Account Count], Account[Coverage] = "No")'),
        Measure("Alias", "[No Active]"),
        Measure("Without", "[Account Count] - [No Active]"),
        Measure("Share", "DIVIDE([No Active], [Account Count])"),
        Measure("Revenue", "SUM(T[A])"),
    ]
    assert declare.count_measures(measures, ["countrows", "distinctcount"]) == {"Account Count", "No Active", "Alias"}


def test_model_counts_leave_companions_out(project_dir):
    model, _ = model_spec.load(project_dir / "model.yaml", rules={**template_rules(), **RULES})
    assert model.counts() == {"measures": 2}
    plain, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    assert plain.counts() == {"measures": 2}


def test_compare_prior_year_generates_measures(tmp_path):
    import textwrap

    import yaml
    from catalog_test_support import MODEL

    from spotultra.core.catalog import layout as catalog_layout
    from spotultra.core.catalog import packaged as catalog_packaged

    rules = yaml.safe_load(
        (catalog_packaged.settings_source() / catalog_layout.REPORT_TEMPLATES_DIR / catalog_layout.DEFAULT_TEMPLATE / "rules.yaml").read_text()
    )

    base = textwrap.dedent(MODEL).replace("name: Shop\n", "name: Shop\ncompare: {prior_year: [Revenue, Rate]}\n")
    base = base.replace(
        '  - {name: Orders, expr: "COUNTROWS(Order)"}\n',
        '  - {name: Orders, expr: "COUNTROWS(Order)"}\n  - {name: Rate, expr: "DIVIDE([Orders], 10)", format: "0.0%"}\n',
    )
    with pytest.raises(SpecError, match="compare: needs a Date table"):
        model_spec.load(tmp_path / "model.yaml", text=base, rules={**template_rules(), **rules})
    text = base.replace("measures:\n", "  Date:\n    m: '#table(type table [Date = date], {})'\n    columns: {Date: date}\nmeasures:\n", 1)
    model, _ = model_spec.load(tmp_path / "model.yaml", text=text, rules={**template_rules(), **rules})
    names = {m.name: m for t in model.tables for m in t.measures}
    assert names["Revenue Prior Year"].expr == "CALCULATE([Revenue], SAMEPERIODLASTYEAR('Date'[Date]))"
    assert names["Revenue vs Prior Year"].expr == "DIVIDE([Revenue] - [Revenue Prior Year], [Revenue Prior Year])"
    assert names["Rate vs Prior Year"].expr == "([Rate] - [Rate Prior Year]) * 100" and "pts" in names["Rate vs Prior Year"].format
    with pytest.raises(SpecError, match="compare: unknown measure 'Nope'"):
        model_spec.load(tmp_path / "model.yaml", text=text.replace("[Revenue, Rate]", "[Nope]"), rules={**template_rules(), **rules})


def _model(tmp_path, columns: str, measures: str = "") -> Path:
    path = tmp_path / "model.yaml"
    path.write_text(
        "name: Shop\ntables:\n  Order:\n    m: '#table(type table [Id = number, Amount = number, Status = text], {})'\n    columns:\n"
        "      Id: int64\n      Amount: decimal\n      Status: string\n" + columns + ("measures:\n" + measures if measures else "")
    )
    return path


def test_check_refuses_a_measure_named_like_a_column_before_deploy(tmp_path):
    with pytest.raises(SpecError, match=r"measure 'Amount' has the name of column Order\[Amount\]; the engine refuses a measure named like a column at deploy"):
        model_spec.load(_model(tmp_path, "", "  - {name: Amount, expr: 'SUM(Order[Amount])'}\n"), rules=template_rules())
    model, _ = model_spec.load(_model(tmp_path, "", "  - {name: Total Amount, expr: 'SUM(Order[Amount])'}\n"), rules=template_rules())
    assert list(model.measures()) == ["Total Amount"]


def test_check_refuses_a_sort_column_computed_from_the_column_it_sorts(tmp_path):
    band = '      Band: {type: string, expr: \'IF(Order[Amount] > 10, "High", "Low")\', sort_by: Band Sort}\n'
    circular = band + "      Band Sort: {type: int64, expr: 'IF(Order[Band] = \"High\", 1, 2)'}\n"
    with pytest.raises(SpecError, match=r"Order\[Band\]: sort_by column 'Band Sort' is computed from Order\[Band\], a circular dependency"):
        model_spec.load(_model(tmp_path, circular), rules=template_rules())
    independent = band + "      Band Sort: {type: int64, expr: 'IF(Order[Amount] > 10, 1, 2)'}\n"
    model, _ = model_spec.load(_model(tmp_path, independent), rules=template_rules())
    assert next(c for c in model.table("Order").columns if c.name == "Band").sort_by == "Band Sort"


def test_row_level_warning_skips_columns_that_build_on_dax_columns(tmp_path):
    columns = (
        "      Lines: {type: int64, expr: 'COUNTROWS(RELATEDTABLE(Order))'}\n      Band: {type: string, expr: 'IF(Order[Lines] > 1, \"Multi\", \"Single\")'}\n"
    )
    _, warnings = model_spec.load(_model(tmp_path, columns), rules=template_rules())
    assert not any("Order[Band]" in w for w in warnings)
    columns = '      Band: {type: string, expr: \'IF(Order[Amount] > 10, "High", "Low")\'}\n'
    _, warnings = model_spec.load(_model(tmp_path, columns), rules=template_rules())
    assert any("Order[Band]" in w and "use only their own row" in w for w in warnings)


def test_model_build_rejects_escaping_name_and_preserves_previous_on_error(project_dir, tmp_path, monkeypatch):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    out = tmp_path / "build"
    folder = tmdl.write(model, out)
    before = {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    def fail(table):
        raise OSError("failed table write")

    monkeypatch.setattr(tmdl, "_table", fail)
    with pytest.raises(OSError, match="failed table write"):
        tmdl.write(model, out)
    assert {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before

    model.name = str(tmp_path / "unrelated")
    outside = tmp_path / "unrelated.SemanticModel"
    outside.mkdir()
    (outside / "keep").touch()
    with pytest.raises(ProjectError, match="single file name"):
        tmdl.write(model, out)
    assert (outside / "keep").is_file()


def test_a_table_error_and_a_measure_named_like_a_column_are_reported_together(project_dir):
    path = project_dir / "model.yaml"
    text = path.read_text().replace("Segment: {type: string, sort_by: SegmentSort}", "Segment: {type: string, sort_by: SegmentSort, from: seg}")
    path.write_text(
        text.replace(
            '  - {name: Orders, expr: "COUNTROWS(Order)"}', '  - {name: Orders, expr: "COUNTROWS(Order)"}\n  - {name: Amount, expr: "SUM(Order[Amount])"}'
        )
    )
    with pytest.raises(SpecError) as refused:
        model_spec.load(path, rules=template_rules())
    assert "Segment" in str(refused.value) and "has the name of column Order[Amount]" in str(refused.value)
