import pytest

from spotultra.core.report import pbir
from spotultra.errors import SpecError


@pytest.mark.parametrize(
    "value,expected",
    [
        ("2025-02-03", "2025-02-03T00:00:00.000000"),
        ("2025-02-03T12:30:00Z", "2025-02-03T12:30:00.000000"),
        ("2025-02-03T12:30:00+02:00", "2025-02-03T10:30:00.000000"),
    ],
)
def test_typed_appearance_datetime_is_encoded_as_a_datetime_literal(value, expected):
    objects = pbir.styled({"window": [{"properties": {"start": {"dateTime": value}, "caption": value}}]})
    properties = objects["window"][0]["properties"]
    assert properties["start"] == {"expr": {"Literal": {"Value": f"datetime'{expected}'"}}}
    assert properties["caption"] == pbir.literal(value)


@pytest.mark.parametrize("value", [None, True, 1, "invalid", "2025-99-99", "2025-01-01' injected"])
def test_invalid_typed_appearance_datetime_is_refused(value):
    with pytest.raises(SpecError, match="ISO date/time"):
        pbir.styled({"dateTime": value})


def test_nullable_appearance_values_are_encoded_as_null_literals():
    null = {"expr": {"Literal": {"Value": "null"}}}
    assert pbir.literal(None) == null
    assert pbir.styled({"optional": None}) == {"optional": null}
    assert pbir.styled({"solid": None}) == {"solid": {"color": null}}
