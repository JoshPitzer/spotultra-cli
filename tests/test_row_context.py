import pytest
from catalog_test_support import MODEL_PROJECT, WORKSPACE

from spotultra import config, datafiles
from spotultra.commands.shared.publish import loading
from spotultra.commands.shared.session import opening
from spotultra.core import dax
from spotultra.core.model import references

MEMBER = config.data(*datafiles.LANGUAGES_DAX)["references"]["member"]


def _model(project_dir):
    (project_dir / "spotultra.yaml").write_text(
        f"project: {MODEL_PROJECT}\nname: Shop\nworkspace: {WORKSPACE}\nsource: {{template: adls-csv, params: {{SourceUrl: u}}}}\n"
    )
    model, _, _, _ = loading.parse_model(opening.open_project(project_dir))
    table = next(t for t in model.tables if any(not c.expr for c in t.columns))
    column = next(c for c in table.columns if not c.expr)
    return model, MEMBER.format(table=f"'{table.name}'", column=column.name), table.name


def _cases(reference: str, table: str) -> list[tuple[str, bool]]:
    return [
        (reference, True),
        (f"{reference} * 2", True),
        (f"({reference} + 1) * 2", True),
        (f"VAR _v = {reference} RETURN _v", True),
        (f"SUM ( {reference} )", False),
        (f"COUNTROWS(FILTER('{table}', {reference} <> BLANK()))", False),
        (f"CALCULATE(COUNTROWS('{table}'), {reference} = 1)", False),
    ]


def test_references_mark_columns_outside_every_function_call(project_dir):
    model, reference, table = _model(project_dir)
    for expr, outside in _cases(reference, table):
        assert bool(dax.references(expr, [t.name for t in model.tables])["unwrapped"]) is outside, expr


@pytest.mark.parametrize("rows", [False, True])
def test_check_refuses_a_bare_column_only_in_a_measure(project_dir, rows):
    model, reference, table = _model(project_dir)
    for expr, outside in _cases(reference, table):
        errors, warnings = [], []
        references.expression(model, "", "", expr, errors, warnings, rows)
        assert bool(errors) is (outside and not rows), expr


def test_a_measure_named_by_its_table_is_not_a_column(project_dir):
    model, _, _ = _model(project_dir)
    owner, measure = next((t.name, m.name) for t in model.tables for m in t.measures)
    errors, warnings = [], []
    references.expression(model, "", "", MEMBER.format(table=f"'{owner}'", column=measure), errors, warnings, False)
    assert errors == []
