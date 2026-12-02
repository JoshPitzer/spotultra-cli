import json
import random
import re
from pathlib import Path

import pytest
from catalog_test_support import WORKSPACE
from exchange_test_support import replay, serving
from text_test_support import read_utf8
from visual_test_support import template_rules

from spotultra.cli import app
from spotultra.commands.develop import check, verify
from spotultra.commands.operate import query as query_cmd
from spotultra.commands.shared import state
from spotultra.commands.shared.session import opening
from spotultra.core import dax
from spotultra.errors import SpecError

TABLES = ["Lead", "Date", "Table", "Order", "Engagement Band", "Order Line", "Year", "Desc"]
MODEL_ID = "00000000-0000-4000-8000-0000000000d1"
DISCOVERY_ID = "00000000-0000-4000-8000-0000000000d2"
OTHER_ID = "00000000-0000-4000-8000-0000000000d3"


def _deployed(project_dir):
    project = opening.open_project(project_dir)
    state.record(project, "semantic_model", item_id=MODEL_ID, workspace_id=WORKSPACE, name="Shop")
    state.record(project, "discovery", item_id=DISCOVERY_ID, workspace_id=WORKSPACE, name="Shop Discovery")


def _query(tenant, project_dir, text, model=None):
    _deployed(project_dir)
    return replay(tenant, project_dir, lambda project, work: query_cmd.run(project, work, text, model), command="query")


def _sent(tenant):
    sent = []
    tenant.query = lambda query: sent.append(query) or []
    return sent


def _failing(tenant, message):
    def fail(query):
        raise Exception(message)

    tenant.query = fail


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("COUNTROWS(Lead)", "COUNTROWS('Lead')"),
        ('CALCULATE([X], Lead[Status] = "Hot Lead, Inbound")', "CALCULATE([X], 'Lead'[Status] = \"Hot Lead, Inbound\")"),
        ('"x Lead)" & Lead[a]', "\"x Lead)\" & 'Lead'[a]"),
        ('"say ""Lead, x"" now"', '"say ""Lead, x"" now"'),
        ("VAR Lead = 1 RETURN MAX(Lead, 2)", "VAR Lead = 1 RETURN MAX(Lead, 2)"),
        ("Engagement Band[Engagement Band] = 1", "'Engagement Band'[Engagement Band] = 1"),
        ("COUNTROWS(Engagement Band)", "COUNTROWS('Engagement Band')"),
        ("DATEADD(Date[Date], -1, YEAR) + Year[x]", "DATEADD('Date'[Date], -1, YEAR) + 'Year'[x]"),
        ("TOPN(5, Order, [Revenue], DESC)", "TOPN(5, 'Order', [Revenue], DESC)"),
        ("EVALUATE Engagement Band", "EVALUATE 'Engagement Band'"),
        ("EVALUATE Order Line ORDER BY Order Line[Qty]", "EVALUATE 'Order Line' ORDER BY 'Order Line'[Qty]"),
        ("EVALUATE Engagement Band", "EVALUATE 'Engagement Band'"),
        ("EVALUATE Order Line ORDER BY Order Line[Qty]", "EVALUATE 'Order Line' ORDER BY 'Order Line'[Qty]"),
        ("Order Line[Qty] * Order[Rate]", "'Order Line'[Qty] * 'Order'[Rate]"),
        ("DATE(2024, 1, 1) + Date[Day]", "DATE(2024, 1, 1) + 'Date'[Day]"),
        ("'Lead'[x] + [Lead] + LeadSource[y]", "'Lead'[x] + [Lead] + LeadSource[y]"),
        ("SUM(Order[x]) // Order, Lead)\n+ 1 -- Table)", "SUM('Order'[x]) // Order, Lead)\n+ 1 -- Table)"),
        ("/* Lead, Order) */ COUNTROWS(Table)", "/* Lead, Order) */ COUNTROWS('Table')"),
        ("lead[x]", "'lead'[x]"),
        ("COUNTROWS(Order) + PERCENTILE.INC(Order[x], 0.5)", "COUNTROWS('Order') + PERCENTILE.INC('Order'[x], 0.5)"),
    ],
)
def test_quote_tables(expr, expected):
    assert dax.quote_tables(expr, TABLES) == expected


def test_references_split_qualified_bare_and_strings():
    found = dax.references("SUMX(ADDCOLUMNS(Order, \"n\", 1), [n]) + 'Order Line'[Qty] + Engagement Band[Band] + [Revenue]", TABLES)
    assert found["qualified"] == [("Order Line", "Qty"), ("Engagement Band", "Band")]
    assert found["bare"] == ["n", "Revenue"]
    assert found["strings"] == {"n"}
    assert found["constructed"] is False


def test_check_fails_offline_on_unknown_references(project_dir):
    (project_dir / "checks.yaml").write_text(
        '- {name: rows, dax: "COUNTROWS(Order)", expect: 0, source: structural}\n'
        '- {name: bad column, dax: "SUM(Order[Missing])", source: structural}\n'
        '- {name: bad table, dax: "SUM(Foo[Bar])", source: structural}\n'
        '- {name: added, dax: "SUMX(ADDCOLUMNS(Order, \\"n\\", 1), [n])", source: structural}\n'
    )
    with pytest.raises(SpecError) as e:
        check.run(opening.open_project(project_dir), None)
    message = str(e.value)
    assert "check 'bad column': unknown column Order[Missing]" in message
    assert "check 'bad table': unknown table 'Foo'" in message
    assert "rows" not in message and "added" not in message


def test_table_constructor_columns_are_not_unknown_references(project_dir):
    (project_dir / "checks.yaml").write_text(
        '- {name: one, dax: "MAXX({1, 2, 3}, [Value])", source: structural}\n'
        '- {name: two, dax: "SUMX({(1, 2), (3, 4)}, [Value1] * [Value2])", source: structural}\n'
        '- {name: plain, dax: "COUNTROWS(Order) + [Value]", source: structural}\n'
    )
    result = check.run(opening.open_project(project_dir), None)
    assert result["warnings"] == ["checks.yaml:3:3: check 'plain': [Value] is not a measure or column in the model"]
    assert dax.references("MAXX({1}, [Value])", TABLES)["constructed"] is True


def test_check_passes_and_warns_on_unresolved_bare_reference(project_dir):
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order) + [Revenue] + [Profit]", source: structural}\n')
    result = check.run(opening.open_project(project_dir), None)
    assert result["checks"] == 1 and "report" not in result
    assert result["warnings"] == ["checks.yaml:1:3: check 'rows': [Profit] is not a measure or column in the model"]


def test_check_reports_report_errors(project_dir, report_dir, tenant):
    from spotultra.core.model import spec as model_spec

    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("values: [Orders]", "values: [Profit]"))
    model = model_spec.load(project_dir / "model.yaml", rules=template_rules())[0]
    with pytest.raises(SpecError, match="unknown measure 'Profit'"):
        replay(tenant, report_dir, lambda project, work: check.run(project, work, shape=model), command="check")
    assert not (report_dir / "build").exists()


def test_verify_quotes_check_dax(project_dir, tenant):
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "COUNTROWS(Order)", expect: 0, source: structural}\n')
    _deployed(project_dir)
    sent = []
    tenant.query = lambda query: sent.append(query) or [{"c0": 0}]
    result = replay(tenant, project_dir, lambda project, work: verify.run(project, work, include_report=False, full=True), command="verify")
    assert any("COUNTROWS('Order')" in q for q in sent)
    assert result["checks"][0]["status"] == "pass"


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        (None, "EVALUATE ROW(\"n\", COUNTROWS('Order'))"),
        (MODEL_ID, "EVALUATE ROW(\"n\", COUNTROWS('Order'))"),
        (DISCOVERY_ID, 'EVALUATE ROW("n", COUNTROWS(Order), "v", COUNTROWS(\'_Values\'))'),
        (OTHER_ID, 'EVALUATE ROW("n", COUNTROWS(Order))'),
    ],
)
def test_query_quotes_with_target_model_names(project_dir, tenant, model, expected):
    sent = _sent(tenant)
    text = 'ROW("n", COUNTROWS(Order), "v", COUNTROWS(_Values))' if model == DISCOVERY_ID else 'ROW("n", COUNTROWS(Order))'
    _query(tenant, project_dir, text, model)
    assert [q.rstrip() for q in sent] == [expected]


def test_unterminated_quote_is_a_spec_error():
    with pytest.raises(SpecError, match="unterminated '"):
        dax.quote_tables("SUM(O'Brien[x]) + 1", ["Lead"])
    with pytest.raises(SpecError, match='unterminated "'):
        dax.quote_tables('"open', ["Lead"])


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("COUNTROWS(Order) // all", "EVALUATE { COUNTROWS('Order') // all\n}"),
        ("[Revenue]", "EVALUATE { [Revenue]\n}"),
        ("FILTER(Order, Order[Id] > 1) -- big", "EVALUATE FILTER('Order', 'Order'[Id] > 1) -- big\n"),
        ("EVALUATE Order", "EVALUATE Order"),
        ("// note\nEVALUATE {1}", "// note\nEVALUATE {1}"),
        ("-- lead in\n[Revenue]", "EVALUATE { -- lead in\n[Revenue]\n}"),
        ("// note\nEVALUATE {1}", "// note\nEVALUATE {1}"),
        ("-- lead in\n[Revenue]", "EVALUATE { -- lead in\n[Revenue]\n}"),
    ],
)
def test_query_wraps_scalars_and_survives_trailing_comments(project_dir, tenant, text, expected):
    sent = _sent(tenant)
    _query(tenant, project_dir, text)
    assert sent == [expected]


def test_query_error_suggests_scalar_form(project_dir, tenant):
    _failing(tenant, "syntax")
    with pytest.raises(query_cmd.ServiceError, match="for a scalar use ROW"):
        _query(tenant, project_dir, "Order[Id] + 1")


def test_measure_names_are_escaped_in_verify():
    assert verify._measures(['Say "hi"', "a]b"]) == 'EVALUATE ROW("Say ""hi""", [Say "hi"], "a]b", [a]]b])'
    assert verify._measure('Say "hi"') == 'EVALUATE ROW("Say ""hi""", [Say "hi"])'


_LITERAL = r'(?:UNICHAR\((\d+)\)|"((?:[^"]|"")*)")'


def _literal(code, text):
    return chr(int(code)) if code else text.replace('""', '"')


def _simulate(values):
    item = dax.escaped("X")
    steps = re.findall(rf", {_LITERAL}, {_LITERAL}\)", item)
    separator = re.fullmatch(rf"CONCATENATEX\(T, I, {_LITERAL}, O, ASC\)", dax.joined("T", "I", "O"))
    out = []
    for value in values:
        for old_code, old_text, new_code, new_text in steps:
            value = value.replace(_literal(old_code, old_text), _literal(new_code, new_text))
        out.append(value)
    return _literal(*separator.groups()).join(out)


@pytest.mark.parametrize(
    "values",
    [
        ["a\tb", "c|d", 'say "hi"', "back\\slash", "\\t", "\\L", "\\\\t", "cr\rlf\n", "\r\n", "😀", "   ", "x" * 64],
        ["10\t20", "30\t40"],
        ["2024-01-01|2024-01-31"],
    ],
)
def test_escaped_join_round_trips_through_the_generated_chain(values):
    assert dax.split_joined(_simulate(values)) == (values, 0)


def test_escaped_join_keeps_long_values_and_decodes_old_markers():
    values = ["short", "y" * 65, "z" * 300, dax.LONG]
    encoded = _simulate(values)
    assert dax.split_joined(encoded) == (values, 0)
    assert dax.split_joined(encoded + dax.SEPARATOR + dax.LONG) == (values, 1)


def test_escaped_join_fuzz():
    rng = random.Random(7)
    alphabet = ["\\", "\t", "\n", "\r", "t", "L", "|", '"', "a", " ", "é", "😀"]
    for _ in range(3000):
        values = ["".join(rng.choice(alphabet) for _ in range(rng.randint(1, 12))) for _ in range(rng.randint(1, 6))]
        assert dax.split_joined(_simulate(values)) == (values, 0)


def _xml_valid(code: int) -> bool:
    return code in (9, 10, 13) or 0x20 <= code <= 0xD7FF or 0xE000 <= code <= 0xFFFD or code >= 0x10000


def test_every_unichar_in_generated_dax_is_xml_valid():
    from spotultra.core.discovery import profile

    generated = [profile.stats_query(100), profile.presence_query(), profile.sample_query(100), dax.escaped("X"), dax.joined("T", "I", "O")]
    sources = [read_utf8(p) for p in Path(dax.__file__).parents[1].rglob("*.py")]
    codes = [int(n) for text in generated + sources for n in re.findall(r"UNICHAR\((\d+)\)", text)]
    assert codes and all(_xml_valid(c) for c in codes), codes
    assert all(_xml_valid(ord(ch)) for text in generated for ch in text)


def test_query_table_shows_all_returned_rows_unless_limited(project_dir, tenant, capsys):
    _deployed(project_dir)
    healthy = [{"Record": str(n)} for n in range(1, 51)]
    rows = [*healthy, {"Record": "51", "Issue": "missing key"}]
    tenant.query = lambda text: rows
    command = ["query", "EVALUATE 'Order'", "-p", str(project_dir), "--authorized-by-user"]
    with serving(tenant):
        app.main(command)
        assert capsys.readouterr().out.splitlines() == ["Record\tIssue", *(row["Record"] + "\t" for row in healthy), "51\tmissing key"]
        app.main([*command, "--max-rows", "50"])
        assert capsys.readouterr().out.splitlines() == ["Record", *(row["Record"] for row in healthy), "... 1 more rows"]
        app.main([*command, "--json", "--max-rows", "50"])
        assert json.loads(capsys.readouterr().out) == rows


def test_query_cells_escape_tab_newlines_and_backslash():
    from spotultra.cli import parser as cli_parser
    from spotultra.cli import render as cli_render

    args = cli_parser.build().parse_args(["query", "x"])
    text = cli_render.render([{"a\tb": "1\t2", "c": "x\ny\\z\r"}], args)
    assert text.splitlines() == ["a\\tb\tc", "1\\t2\tx\\ny\\\\z\\r"]


@pytest.mark.parametrize("text", ["INFO.COLUMNS()", "EVALUATE info.view.tables()", '// note\nFILTER(INFO.MEASURES(), [Name] = "x")'])
def test_query_error_on_info_function_explains_and_keeps_service_text(project_dir, tenant, text):
    _failing(tenant, "Failed to execute the DAX query.")
    with pytest.raises(query_cmd.ServiceError) as e:
        _query(tenant, project_dir, text)
    message = str(e.value)
    assert message.startswith("Failed to execute the DAX query.\nINFO functions are not available on this model; instead, do one of:\n")
    assert "\nrun `spotultra dictionary`, which writes the model's tables, columns and measures to dictionary.md" in message
    assert message.endswith("\nuse SUMMARIZECOLUMNS over the table") and "wrapped as" not in message


def test_query_error_mentioning_info_in_a_string_is_not_rewritten(project_dir, tenant):
    _failing(tenant, "syntax")
    with pytest.raises(query_cmd.ServiceError, match="for a scalar use ROW") as e:
        _query(tenant, project_dir, 'ROW("v", "INFO.COLUMNS") + 1')
    assert "INFO functions" not in str(e.value)


def test_reserved_variable_names_are_listed_as_written():
    assert dax.reserved_variables("VAR AsOf = 1 VAR Status = 2 VAR MinA = 3 VAR _status = 4 VAR id = 5 RETURN 1") == ["Status", "MinA", "id"]
    assert dax.reserved_variables('VAR Total = "VAR Date = 1" RETURN [Date]') == []


def test_check_rejects_variables_named_after_dax_functions(project_dir):
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace('expr: "COUNTROWS(Order)"', 'expr: "VAR Status = COUNTROWS(Order) VAR MinA = 1 RETURN Status + MinA"'))
    (project_dir / "checks.yaml").write_text('- {name: rows, dax: "VAR id = COUNTROWS(Order) RETURN id", expect: 0, source: structural}\n')
    with pytest.raises(SpecError) as e:
        check.run(opening.open_project(project_dir), None)
    message = str(e.value)
    assert "measure 'Orders': VAR Status is named after a DAX function or reserved word" in message and "rename it (for example _Status)" in message
    assert "VAR MinA" in message and "check 'rows': VAR id" in message


def test_sixty_one_checks_validate_and_all_run(project_dir, tenant):
    names = [f"c{i}" for i in range(61)]
    (project_dir / "checks.yaml").write_text("".join(f'- {{name: {name}, dax: "COUNTROWS(Order)", expect: 0, source: structural}}\n' for name in names))
    result = check.run(opening.open_project(project_dir), None)
    assert result["checks"] == len(names) and result["warnings"] == []

    _deployed(project_dir)
    tenant.query = lambda query: [{alias: 0 for alias in re.findall(r'"(c\d+)"', query)}]
    verified = replay(
        tenant, project_dir, lambda project, work: verify.run(project, work, include_report=False, parts=("checks",), full=True), command="verify"
    )
    assert [(c["name"], c["status"]) for c in verified["checks"]] == [(name, "pass") for name in names]
