from copy import deepcopy
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import cache

import pytest

from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.report import palette
from spotultra.core.report.fields import Ref
from spotultra.errors import SpecError

COLOURS = ["#112233", "#AABBCC"]
GROUP = Ref("Column", "Product Groups", "Group Name", "string")
FIRST = Ref("Measure", "Business Metrics", "Revenue", "double")
SECOND = Ref("Measure", "Business Metrics", "Cost", "double")


@cache
def _profiles():
    return catalog_content.read_visual_authoring(catalog_packaged.visual_authoring_source().parent)


def _profile(native="clusteredColumnChart"):
    return deepcopy(_profiles()[native]["palette"])


def _colour(entry, prop="fill"):
    return entry["properties"][prop]["solid"]["color"]["expr"]["Literal"]["Value"]


def _value(entry):
    return entry["selector"]["data"][0]["scopeId"]["Comparison"]["Right"]["Literal"]["Value"]


def test_category_palette_targets_actual_member_identities_and_cycles_without_mutation():
    refs = {"Category": [GROUP], "Y": [FIRST]}
    members = {palette.key(GROUP): ["North", "O'Brien", "North", None, "South"]}
    original = deepcopy((COLOURS, refs, members))
    entries = palette.entries(COLOURS, refs, members, profile=_profile())

    assert len(entries) == 5
    assert _colour(entries[0], "defaultColor") == "'#112233'"
    assert [_colour(entry) for entry in entries[1:]] == ["'#112233'", "'#AABBCC'", "'#112233'", "'#AABBCC'"]
    assert [_value(entry) for entry in entries[1:]] == ["'North'", "'O''Brien'", "null", "'South'"]
    for entry in entries[1:]:
        condition = entry["selector"]["data"][0]["scopeId"]["Comparison"]
        assert condition["ComparisonKind"] == 0
        assert condition["Left"] == GROUP.field()
    assert (COLOURS, refs, members) == original


def test_series_members_take_precedence_over_categories():
    category = Ref("Column", "Calendar", "Month", "string")
    refs = {"Category": [category], "Series": [GROUP], "Y": [FIRST]}

    assert palette.requirements(refs, _profile()) == [GROUP]
    entries = palette.entries(COLOURS, refs, {palette.key(GROUP): ["A", "B"]}, profile=_profile())
    assert entries[1]["selector"]["data"][0]["scopeId"]["Comparison"]["Left"] == GROUP.field()


def test_treemap_group_members_define_colours_without_using_detail_identifiers():
    detail = Ref("Column", "Product Groups", "Product Name", "string")
    refs = {"Group": [GROUP], "Details": [detail], "Values": [FIRST]}
    members = {palette.key(GROUP): ["North", "O'Brien", None]}
    before = deepcopy((refs, members))

    assert palette.requirements(refs, _profile("treemap")) == [GROUP]
    entries = palette.entries(COLOURS, refs, members, profile=_profile("treemap"))
    assert set(entries[0]["properties"]) == {"fill"}
    assert [_value(entry) for entry in entries[1:]] == ["'North'", "'O''Brien'", "null"]
    assert [_colour(entry) for entry in entries[1:]] == ["'#112233'", "'#AABBCC'", "'#112233'"]
    assert all(entry["selector"]["data"][0]["scopeId"]["Comparison"]["Left"] == GROUP.field() for entry in entries[1:])
    assert (refs, members) == before


def test_values_measure_roles_use_metadata_without_detail_member_queries():
    detail = Ref("Column", "Observations", "Observation ID", "int64")
    refs = {"Details": [detail], "Values": [FIRST, SECOND]}

    assert palette.requirements(refs, _profile("treemap")) == []
    entries = palette.entries(COLOURS, refs, profile=_profile("treemap"))
    assert [entry["selector"] for entry in entries[1:]] == [{"metadata": "Business Metrics.Revenue"}, {"metadata": "Business Metrics.Cost"}]
    assert [_colour(entry) for entry in entries[1:]] == ["'#112233'", "'#AABBCC'"]


def test_multiple_measures_use_metadata_without_category_queries():
    refs = {"Category": [GROUP], "Y": [FIRST], "Y2": [SECOND]}

    assert palette.requirements(refs, _profile("lineChart")) == []
    entries = palette.entries(COLOURS, refs, profile=_profile("lineChart"))
    assert [entry["selector"] for entry in entries[1:]] == [{"metadata": "Business Metrics.Revenue"}, {"metadata": "Business Metrics.Cost"}]
    assert [_colour(entry) for entry in entries[1:]] == ["'#112233'", "'#AABBCC'"]


def test_multiple_measures_in_a_series_get_joint_identity_and_metadata_selectors():
    refs = {"Series": [GROUP], "Y": [FIRST, SECOND]}
    entries = palette.entries([*COLOURS, "#445566"], refs, {palette.key(GROUP): ["One", "Two"]}, profile=_profile())

    assert len(entries) == 5
    assert [entry["selector"]["metadata"] for entry in entries[1:]] == ["Business Metrics.Revenue", "Business Metrics.Cost"] * 2
    assert [_value(entry) for entry in entries[1:]] == ["'One'", "'One'", "'Two'", "'Two'"]
    assert [_colour(entry) for entry in entries[1:]] == ["'#112233'", "'#AABBCC'", "'#445566'", "'#112233'"]


@pytest.mark.parametrize(
    ("data_type", "value", "expected"),
    [
        ("string", "text's", "'text''s'"),
        ("boolean", True, "true"),
        ("boolean", False, "false"),
        ("int64", 28, "28L"),
        ("double", 2.75, "2.75D"),
        ("decimal", Decimal("1.250"), "1.250M"),
        ("dateTime", "2025-02-03T10:20:30", "datetime'2025-02-03T10:20:30.000000'"),
        ("dateTime", date(2025, 2, 3), "datetime'2025-02-03T00:00:00.000000'"),
        ("dateTime", datetime(2025, 2, 3, tzinfo=UTC), "datetime'2025-02-03T00:00:00.000000'"),
        ("int64", None, "null"),
    ],
)
def test_scope_literals_preserve_actual_member_types(data_type, value, expected):
    ref = Ref("Column", "Unrelated table", "Different property", data_type)
    entries = palette.entries(COLOURS, {"Category": [ref], "Y": [FIRST]}, {palette.key(ref): [value]}, profile=_profile())

    assert _value(entries[1]) == expected
    assert entries[1]["selector"]["data"][0]["scopeId"]["Comparison"]["Left"] == ref.field()


@pytest.mark.parametrize(
    ("data_type", "value"),
    [("int64", True), ("string", 1), ("boolean", "true"), ("double", float("nan")), ("double", float("inf")), ("dateTime", "not a date")],
)
def test_mismatched_member_types_are_refused(data_type, value):
    ref = Ref("Column", "Anything", "Member", data_type)
    with pytest.raises(SpecError, match="incompatible"):
        palette.entries(COLOURS, {"Category": [ref]}, {palette.key(ref): [value]}, profile=_profile())


def test_multicolour_category_palette_refuses_unresolved_members():
    with pytest.raises(SpecError, match="needs actual members of Product Groups"):
        palette.entries(COLOURS, {"Category": [GROUP], "Y": [FIRST]}, profile=_profile())


def test_empty_member_result_is_valid_for_an_empty_visual():
    assert len(palette.entries(COLOURS, {"Category": [GROUP]}, {palette.key(GROUP): []}, profile=_profile())) == 1


def test_single_colour_and_empty_palettes_need_no_member_lookup():
    assert palette.entries([], {"Category": [GROUP]}, profile=_profile()) == []
    entries = palette.entries(["#aabbcc"], {"Category": [GROUP]}, profile=_profile())
    assert len(entries) == 1 and _colour(entries[0]) == "'#AABBCC'"


def test_one_measure_without_a_group_uses_its_first_series_colour():
    entries = palette.entries(COLOURS, {"Y": [FIRST]}, profile=_profile())
    assert len(entries) == 2 and _colour(entries[1]) == "'#112233'"


@pytest.mark.parametrize("colours", [None, "#112233", ["bad"], [True], ["#123"], ["#112233", "red"]])
def test_invalid_palette_colours_are_refused(colours):
    with pytest.raises(SpecError, match="ordered list"):
        palette.entries(colours, {"Category": [GROUP]}, profile=_profile())


def test_ambiguous_or_missing_colour_bindings_are_refused():
    other = Ref("Column", "Elsewhere", "Member", "string")
    with pytest.raises(SpecError, match="one category or series"):
        palette.requirements({"Series": [GROUP, other]}, _profile())
    with pytest.raises(SpecError, match="one category or series"):
        palette.requirements({"Category": [FIRST]}, _profile())
    with pytest.raises(SpecError, match="choose a visual with a supported colour field:\ncategory\nseries\nmeasure"):
        palette.entries(COLOURS, {}, profile=_profile())


@pytest.mark.parametrize("profile", [None, {}])
def test_missing_yaml_palette_profiles_are_refused_without_a_runtime_fallback(profile):
    with pytest.raises(SpecError, match="visual authoring YAML definitions"):
        palette.requirements({"Category": [GROUP]}, profile)
    with pytest.raises(SpecError, match="visual authoring YAML definitions"):
        palette.entries(COLOURS, {"Category": [GROUP]}, profile=profile)
    with pytest.raises(SpecError, match="visual authoring YAML definitions"):
        palette.objects(COLOURS, {"Category": [GROUP]}, None, profile)
