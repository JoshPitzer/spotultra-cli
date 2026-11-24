import pytest

from spotultra import config, datafiles
from spotultra.core.model import declare, policy

PARAMETERS = policy.names()
CULTURES = ["en-US", "de-DE"]
SORTED = ["yyyyMMdd", "yyyy-MM-dd", "yyyy-MM-ddTHH:mm:ss", "yyyy-MM-dd'T'HH:mm:ss'Z'", "yyyy-MM-dd HH:mm:ss.fff", "yyyy/MM/dd", "yyyyMM"]
UNSORTED = [
    "dd/MM/yyyy",
    "MM/dd/yyyy",
    "MMM d yyyy",
    "MMM d, yyyy",
    "yyyy-M-d",
    "yy-MM-dd",
    "yyyy-dd-MM",
    "yyyy-MM-dd hh:mm tt",
    "yyyy-MM-ddTHH:mm:sszzz",
    "dddd yyyy-MM-dd",
]
FILTER = "Order Date"
NAVIGATION = 'Source{[Schema = "dbo", Item = "Orders"]}[Data]'
ALL = pytest.mark.parametrize("parameter", PARAMETERS)
EVERY_CULTURE = pytest.mark.parametrize("culture", CULTURES)


def _column(kind: str, culture: str = CULTURES[0], fmt: str | None = None) -> dict:
    return {"name": "Ordered", "from": FILTER, "kind": kind, "culture": culture, "format": fmt}


def _columns(filter_column: dict) -> list[dict]:
    return [{"name": "Order ID", "from": "OrderID", "kind": "int64", "culture": filter_column["culture"], "format": None}, filter_column]


def _steps(m: str) -> dict[str, str]:
    body = m.split("let\n", 1)[1].rsplit("\nin\n", 1)[0]
    lines = [line.strip() for line in body.split("\n") if line.startswith("    ") and not line.startswith("     ")]
    return dict(line.rstrip(",").split(" = ", 1) for line in lines)


def _refused(reason: str, parameter: str) -> list[str]:
    lines = reason.splitlines()
    assert parameter in lines[0], reason
    assert lines[0].endswith(":"), reason
    assert any("through a view" in line for line in lines[1:]), reason
    assert any("another date column" in line for line in lines[1:]), reason
    assert any("without incremental refresh" in line for line in lines[1:]), reason
    return lines


def _reason(name: str, **values: str) -> list[str]:
    held = config.data(*datafiles.LANGUAGES_M)["bound"]["reasons"][name]
    return [held["text"].format(**values), *(option.format(**values) for option in held["options"])]


@ALL
@EVERY_CULTURE
def test_a_datetime_column_compares_with_the_bare_parameter(parameter, culture):
    assert declare.bound(parameter, _column("datetime", culture)) == (parameter, None)


@ALL
@EVERY_CULTURE
def test_a_date_column_without_a_format_has_no_bound_and_gives_the_date_reason(parameter, culture):
    text, reason = declare.bound(parameter, _column("date", culture))
    expected = _reason("date", parameter=parameter, column=FILTER)
    assert text is None
    assert reason.splitlines()[0] == expected[0]
    assert all(option in reason for option in expected[1:])


@ALL
@EVERY_CULTURE
@pytest.mark.parametrize("kind", ["date", "datetime"])
@pytest.mark.parametrize("fmt", SORTED)
def test_text_in_a_sorted_pattern_compares_with_the_parameter_as_text_in_that_pattern(parameter, culture, kind, fmt):
    text, reason = declare.bound(parameter, _column(kind, culture, fmt))
    assert reason is None
    assert text == f'DateTime.ToText({parameter}, [Format = {declare.m_text(fmt)}, Culture = "{culture}"])'
    assert text.split(", ", 1)[1].rstrip(")") in declare.converter(kind, culture, fmt)


@ALL
@EVERY_CULTURE
@pytest.mark.parametrize("kind", ["date", "datetime"])
@pytest.mark.parametrize("fmt", UNSORTED)
def test_text_in_a_pattern_out_of_date_order_has_no_bound_and_says_why(parameter, culture, kind, fmt):
    text, reason = declare.bound(parameter, _column(kind, culture, fmt))
    assert text is None
    first = _refused(reason, parameter)[0]
    assert "cannot be compared in date order" in first
    assert f"`{fmt}`" in first
    assert FILTER in first


@ALL
def test_a_filter_no_model_column_reads_has_no_bound_and_says_how_to_declare_it(parameter):
    text, reason = declare.bound(parameter, None)
    assert text is None
    assert parameter in reason
    assert "model column whose `from` it is" in reason


@ALL
@EVERY_CULTURE
def test_an_integer_column_with_no_declared_date_pattern_has_no_bound_and_says_why(parameter, culture):
    text, reason = declare.bound(parameter, _column("int64", culture))
    assert text is None
    first = _refused(reason, parameter)[0]
    assert "integer" in first
    assert first == _reason("integer", parameter=parameter, column=FILTER)[0]
    assert FILTER in first


@ALL
@pytest.mark.parametrize("kind", ["string", "double", "decimal", "boolean"])
def test_a_column_that_holds_no_date_has_no_bound_and_says_why(parameter, kind):
    text, reason = declare.bound(parameter, _column(kind))
    assert text is None
    first = _refused(reason, parameter)[0]
    assert kind in first
    assert "no date pattern" in first


@ALL
@pytest.mark.parametrize("column", [_column("datetime"), *(_column("date", c, f) for c in CULTURES for f in SORTED)])
def test_the_bound_converts_the_parameter_and_never_names_the_column(parameter, column):
    text, _ = declare.bound(parameter, column)
    assert parameter in text
    assert FILTER not in text


def test_a_datetime_filter_column_writes_its_bounds_into_the_filtered_step():
    column = _column("datetime")
    start, end = (declare.bound(p, column)[0] for p in PARAMETERS)
    steps = _steps(declare.table_m(NAVIGATION, _columns(column), None, FILTER))
    assert list(steps)[:3] == ["Raw", "Filtered", "Kept"]
    assert steps["Filtered"] == f'Table.SelectRows(Raw, each [#"{FILTER}"] >= {start} and [#"{FILTER}"] < {end})'


@pytest.mark.parametrize("column", [_column("datetime"), *(_column(k, c, f) for k in ("date", "datetime") for c in CULTURES for f in SORTED[:3])])
def test_given_bounds_fill_the_filtered_step_and_leave_the_other_steps_unchanged(column):
    bounds = tuple(declare.bound(p, column)[0] for p in PARAMETERS)
    start, end = bounds
    filtered = config.data(*datafiles.LANGUAGES_M)["steps"]["filtered"]
    plain = _steps(declare.table_m(NAVIGATION, _columns(column), None, FILTER))
    steps = _steps(declare.table_m(NAVIGATION, _columns(column), None, FILTER, bounds=bounds))
    assert list(steps) == list(plain)
    assert steps == {**plain, filtered: steps[filtered]}
    assert list(steps)[:3] == ["Raw", "Filtered", "Kept"]
    assert steps["Filtered"] == f'Table.SelectRows(Raw, each [#"{FILTER}"] >= {start} and [#"{FILTER}"] < {end})'
    assert steps["Kept"].startswith("Table.SelectColumns(Filtered, ")
