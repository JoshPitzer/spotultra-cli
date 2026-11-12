from copy import deepcopy

import pytest

from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.report import authoring, pbir
from spotultra.errors import SpecError


def _definition(properties=None, target="objects.display"):
    return {
        "slots": {
            "appearance_part": {
                "label": "Appearance part",
                "target": target,
                "properties": properties or {"enabled": {"type": {"bool": True}}},
            }
        }
    }


def _value(dtype, value):
    result = authoring.materialize(_definition({"choice": {"type": dtype}}), {"appearance_part": {"choice": value}})
    return result["objects"]["display"][0]["properties"]["choice"]


def test_slots_compile_from_catalog_metadata_to_native_objects_and_container(catalog_root):
    definitions = catalog_content.read_visual_authoring(catalog_root / catalog_layout.SETTINGS_DIR)
    definition = definitions["treemap"]
    values = {
        "labels": {"fontFamily": "Consolas", "fontSize": 19, "color": "#123456"},
        "legend": {"position": "BottomCenter"},
        "container_title": {"show": True, "fontColor": {"solid": "#ABCDEF"}, "fontSize": 23},
    }
    before = deepcopy((definition, values))
    result = authoring.materialize(definition, values)
    assert result["objects"]["labels"] == [{"properties": {"fontFamily": "Consolas", "fontSize": 19, "color": {"solid": "#123456"}}}]
    assert result["objects"]["legend"] == [{"properties": {"position": "BottomCenter"}}]
    assert result["container"]["title"] == [{"properties": {"show": True, "fontColor": {"solid": "#ABCDEF"}, "fontSize": 23}}]
    assert pbir.styled(result)["objects"]["labels"][0]["properties"]["fontSize"] == pbir.literal(19)
    assert (definition, values) == before


def test_plain_visual_interior_colors_use_its_named_slots(catalog_root):
    definition = catalog_content.read_visual_authoring(catalog_root / catalog_layout.SETTINGS_DIR)["keyDriversVisual"]
    result = authoring.materialize(definition, {"keyInfluencersVisual": {"primaryColor": "#123456", "fontColor": "#ABCDEF"}})
    assert result["objects"] == {"keyInfluencersVisual": [{"properties": {"primaryColor": {"solid": "#123456"}, "fontColor": {"solid": "#ABCDEF"}}}]}


def test_arbitrary_slot_control_and_target_names_are_driven_by_data():
    definition = _definition({"custom_control": {"type": {"numeric": True}}}, "objects.custom_group")
    values = {"appearance_part": {"custom_control": 4.25}}
    first = authoring.materialize(definition, values)
    definition["slots"]["appearance_part"]["target"] = "visualContainerObjects.changed_group"
    changed = authoring.materialize(definition, values)
    assert first == {"objects": {"custom_group": [{"properties": {"custom_control": 4.25}}]}, "container": {}}
    assert changed == {"objects": {}, "container": {"changed_group": [{"properties": {"custom_control": 4.25}}]}}


@pytest.mark.parametrize("values", [None, {}])
def test_absent_appearance_values_need_no_slot_definition(values):
    assert authoring.materialize({}, values) == {"objects": {}, "container": {}}


@pytest.mark.parametrize(
    "dtype,value,expected",
    [
        ({"bool": True}, False, False),
        ({"numeric": True}, 1.5, 1.5),
        ({"integer": True}, 3, 3),
        ({"text": True}, "", ""),
        ({"formatting": {"fontFamily": True}}, "Consolas", "Consolas"),
        ({"formatting": {"fontSize": True}}, 18.5, 18.5),
        ({"formatting": {"labelDisplayUnits": True}}, 1000, 1000),
        ({"formatting": {"formatString": True}}, "0.0%", "0.0%"),
        ({"fill": {"solid": {"color": True}}}, "#123456", {"solid": "#123456"}),
        ({"fill": {"solid": {"color": True}}}, {"solid": {"color": "#ABCDEF"}}, {"solid": "#ABCDEF"}),
        ({"fill": {"solid": {"color": {"nullable": True}}}}, None, {"solid": None}),
        ({"dateTime": True}, "2026-11-10", {"dateTime": "2026-11-10T00:00:00"}),
        ({"variant": [{"numeric": True}, {"dateTime": True}]}, 12.5, 12.5),
        ({"variant": [{"numeric": True}, {"dateTime": True}], "variantDeleteEmpty": True}, "", None),
        ({"flagsEnumeration": {"allMembers": [{"value": 1}, {"value": 4}]}}, 5, 5),
        ({"enumerationList": {"members": {"allMembers": [{"value": "One"}, {"value": "Two"}]}}}, ["One", "Two"], ["One", "Two"]),
        ({"none": True}, None, None),
        ({"misc": {"imageUrl": True}}, "asset.png", "asset.png"),
        ({"reference": {"section": True}}, "Summary", "Summary"),
    ],
)
def test_literal_controls_follow_declared_type_descriptors(dtype, value, expected):
    assert _value(dtype, value) == expected


@pytest.mark.parametrize(
    "dtype,value",
    [
        ({"bool": True}, 1),
        ({"numeric": True}, True),
        ({"numeric": True}, float("nan")),
        ({"numeric": True}, float("inf")),
        ({"numeric": True}, 10**400),
        ({"integer": True}, 3.0),
        ({"text": True}, 3),
        ({"formatting": {"fontFamily": True}}, " "),
        ({"formatting": {"fontSize": True}}, 0),
        ({"formatting": {"fontSize": True}}, -1),
        ({"fill": {"solid": {"color": True}}}, None),
        ({"fill": {"solid": {"color": True}}}, "#123"),
        ({"dateTime": True}, "not a date"),
        ({"enumeration": {"allMembers": [{"value": 0}, {"value": 1}]}}, False),
        ({"enumeration": {"allMembers": [{"value": "One"}]}}, "one"),
        ({"flagsEnumeration": {"allMembers": [{"value": 1}, {"value": 4}]}}, 2),
        ({"flagsEnumeration": {"allMembers": [{"value": 1}, {"value": 4}]}}, -1),
        ({"none": True}, "value"),
        ({"variant": [{"numeric": True}, {"dateTime": True}]}, "wrong"),
    ],
)
def test_invalid_literal_controls_are_refused(dtype, value):
    with pytest.raises(SpecError, match="appearance"):
        _value(dtype, value)


@pytest.mark.parametrize(
    "dtype,value",
    [
        ({"enumeration": True}, "One"),
        ({"fill": True}, "#123456"),
        ({"fill": {"solid": True}}, "#123456"),
        ({"enumerationList": True}, []),
        ({"image": False}, {}),
    ],
)
def test_malformed_yaml_control_types_produce_validation_errors(dtype, value):
    with pytest.raises(SpecError, match="appearance"):
        _value(dtype, value)


@pytest.mark.parametrize("values", [[], "wrong", {"missing_slot": {}}, {"appearance_part": []}, {"appearance_part": {"missing_control": True}}])
def test_unknown_or_malformed_slots_fail_without_mutating_values(values):
    definition = _definition()
    before = deepcopy((definition, values))
    with pytest.raises(SpecError, match="appearance"):
        authoring.materialize(definition, values)
    assert (definition, values) == before


@pytest.mark.parametrize("target", ["query.Target", "objects", "objects.group.nested", None])
def test_slot_targets_cannot_extend_beyond_native_presentation_groups(target):
    with pytest.raises(SpecError, match="slot target"):
        authoring.materialize(_definition(target=target), {"appearance_part": {"enabled": True}})


def test_position_edits_use_the_existing_measured_element_command(catalog_root):
    definition = catalog_content.read_visual_authoring(catalog_root / catalog_layout.SETTINGS_DIR)["treemap"]
    with pytest.raises(SpecError, match=r"measured box.*--elements"):
        authoring.materialize(definition, {"placement": {"x": 30}})


def test_opaque_structured_literals_are_retained_without_mutation():
    values = [{"textRuns": [{"value": "A caption", "textStyle": {"fontFamily": "Consolas", "fontSize": "12pt"}}]}]
    before = deepcopy(values)
    result = _value({"paragraphs": {}}, values)
    assert result == before and result is not values
    result[0]["textRuns"][0]["value"] = "Changed"
    assert values == before


@pytest.mark.parametrize("key", ["expr", "Expression", "Column", "Measure", "SourceRef", "SelectRef", "Aggregation", "queryState"])
def test_structured_appearance_values_cannot_add_model_expressions(key):
    with pytest.raises(SpecError, match="model bindings and expressions"):
        _value({"fillRule": {}}, {"nested": [{key: {"Property": "Other field"}}]})


def test_literal_asset_property_names_are_not_confused_with_model_references():
    value = {"properties": {"Column": "A caption", "Measure": "A unit"}}
    assert _value({"geoJson": {"contentType": "geojson"}}, value) == value


def test_image_controls_follow_declared_required_subproperties():
    dtype = {"image": {"subProperties": {"name": {"required": True, "type": "expr"}, "url": {"required": True, "type": "expr"}}}}
    assert _value(dtype, {"name": "Mark", "url": "mark.svg"}) == {"name": "Mark", "url": "mark.svg"}
    for value in ({"name": "Mark"}, {"name": "Mark", "url": "mark.svg", "unexpected": True}):
        with pytest.raises(SpecError, match="image properties"):
            _value(dtype, value)


def test_staging_evidence_requirement_is_defined_by_data():
    definition = _definition()
    definition["slots"]["appearance_part"]["staging"] = {
        "when": {"control": "enabled", "equals": True},
        "requires": {"path": "observed.feature", "type": "object"},
        "message": "Record source evidence before enabling this feature.",
    }
    values = {"appearance_part": {"enabled": True}}
    for context in ({}, {"observed": {"feature": False}}, {"observed": {"feature": {}}}):
        with pytest.raises(SpecError, match="Record source evidence"):
            authoring.materialize(definition, values, context=context)
    context = {"observed": {"feature": {"sample": [1, 2, 3, 4]}}}
    before = deepcopy(context)
    assert authoring.materialize(definition, values, context=context)["objects"]["display"][0]["properties"]["enabled"] is True
    assert context == before
    assert authoring.materialize(definition, {"appearance_part": {"enabled": False}}, context={})["objects"]
    assert authoring.materialize(definition, values)["objects"]


def test_shared_shadow_slot_uses_observed_staging_evidence(catalog_root):
    definition = catalog_content.read_visual_authoring(catalog_root / catalog_layout.SETTINGS_DIR)["treemap"]
    with pytest.raises(SpecError, match="observed shadow evidence"):
        authoring.materialize(definition, {"container_drop_shadow": {"show": True}}, context={"surface": {"shadow": False}})
