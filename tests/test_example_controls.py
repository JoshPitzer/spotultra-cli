from copy import deepcopy

import pytest
from PIL import Image, ImageDraw

from spotultra.commands.design.example.controls import checks as control_checks
from spotultra.commands.design.example.controls import design as control_design
from spotultra.commands.design.example.controls import styles as control_styles
from spotultra.errors import ProjectError

FONT = {"fontFamily": "Arial, sans-serif", "fontSize": "10pt", "fontWeight": "normal", "transform": "none", "character_spacing": ""}
BOXES = [[10, 10, 60, 60], [80, 10, 230, 60], [10, 90, 390, 160]]


def _label(text, box, alignment="center", **typography):
    return {"text": text, "box": box, "alignment": alignment, "typography": {**FONT, **typography}}


def _button(identity, box, label=None, icon=None, state="normal", intent="action", binding=None):
    return {
        "id": identity,
        "kind": "button",
        "box": box,
        "radius": 6,
        "shadow": False,
        "state": state,
        "label": label,
        "icon": icon,
        "action": {"intent": intent, "binding": binding},
    }


def _choices():
    return [
        {
            "box": BOXES[0],
            "items": [
                _button(
                    "details",
                    BOXES[0],
                    icon={"name": "information", "box": [25, 25, 45, 45], "size": 20, "placement": "left", "weight": 1},
                    intent="information",
                ),
            ],
        },
        {
            "box": BOXES[1],
            "items": [
                _button(
                    "restart",
                    BOXES[1],
                    _label("Start again", [120, 25, 215, 45]),
                    {"name": "reset", "box": [92, 25, 110, 44], "size": 18, "placement": "left", "weight": 1},
                    intent="reset_filters",
                ),
            ],
        },
        {
            "box": BOXES[2],
            "items": [
                {
                    "id": "period_heading",
                    "kind": "text",
                    "box": [20, 105, 100, 145],
                    "radius": 0,
                    "shadow": False,
                    "state": "normal",
                    "label": _label("Granularity", [20, 117, 95, 132], "left", fontWeight="bold"),
                    "icon": None,
                    "action": None,
                },
                _button("period_day", [115, 100, 235, 150], _label("Daily", [135, 117, 210, 132]), intent="select_period"),
                _button("period_week", [250, 100, 375, 150], _label("Weekly", [270, 117, 350, 132]), state="selected", intent="select_period"),
            ],
        },
    ]


def _entry(boxes=None):
    return {
        "status": "captured",
        "regions": [[0, 0, 420, 180]],
        "excludes": [],
        "elements": [{"region": [0, 0, 420, 180], "items": [{"box": list(box), "fill": "#FFFFFF", "parts": []} for box in boxes or BOXES]}],
    }


def _layer():
    image = Image.new("RGBA", (420, 180), (255, 255, 255, 0))
    draw = ImageDraw.Draw(image)
    fills = {"details": "#335B80", "restart": "#553344", "period_day": "#FFFFFF", "period_week": "#234D6F", "period_heading": "#F4F4F4"}
    label_inks = {"restart": "#F1F1F1", "period_heading": "#1C2D3E", "period_day": "#445566", "period_week": "#FAFAFA"}
    for group in _choices():
        for item in group["items"]:
            left, top, right, bottom = item["box"]
            draw.rectangle((left, top, right - 1, bottom - 1), fill=fills[item["id"]])
            if item["label"]:
                left, top, right, bottom = item["label"]["box"]
                draw.rectangle((left, top, right - 1, bottom - 1), fill=label_inks[item["id"]])
            if item["icon"]:
                left, top, right, bottom = item["icon"]["box"]
                draw.rectangle((left, top, right - 1, bottom - 1), fill="#B5E3F8" if item["id"] == "details" else "#FFFFFF")
    return image


def _items(materialized):
    return {item["id"]: item for outer in materialized for item in outer["items"]}


def _props(item, group):
    entries = item["objects"][group]
    return next((entry["properties"] for entry in entries if entry.get("selector") == {"id": "default"}), entries[0]["properties"])


def _saved():
    entry = _entry()
    entry["design"] = control_design.validate(entry, _choices())
    entry["control_visuals"] = control_styles.materialize(entry, _layer())
    entry["control_visuals_source"] = control_checks.fingerprint(entry)
    return entry


@pytest.mark.parametrize("radius", [0, 3, 6])
def test_native_action_button_corners_keep_staged_round_edge_in_every_state(radius):
    entry, given = _entry(), _choices()
    given[0]["items"][0]["radius"] = radius
    entry["design"] = control_design.validate(entry, given)
    shape = _items(control_styles.materialize(entry, _layer()))["details"]["objects"]["shape"]
    geometry = next(item["properties"] for item in shape if "selector" not in item)

    assert geometry["rectangleRoundedCurve"] == radius
    assert geometry["tileShape"] == ("rectangle" if radius == 0 else "rectangleRoundedByPixel")
    assert "roundEdge" not in geometry
    assert all(item["properties"]["rectangleRoundedCurve"] == radius for item in shape if "selector" in item)
    assert {item["selector"]["id"] for item in shape if "selector" in item} == {"default", "hover", "press", "disabled"}


@pytest.mark.parametrize("alignment", ["left", "center", "right"])
def test_static_control_headings_retain_their_reviewed_alignment(alignment):
    entry, given = _entry(), _choices()
    given[2]["items"][0]["label"]["alignment"] = alignment
    entry["design"] = control_design.validate(entry, given)
    entry["control_visuals"] = control_styles.materialize(entry, _layer())
    entry["control_visuals_source"] = control_checks.fingerprint(entry)

    assert _items(entry["control_visuals"])["period_heading"]["label_style"]["alignment"] == alignment
    assert control_checks.problems(entry) == []
    _items(entry["control_visuals"])["period_heading"]["label_style"]["alignment"] = "justify"
    assert "alignment" in " ".join(control_checks.problems(entry))


def test_control_interpretation_covers_each_outer_box_once_and_preserves_group_children_without_mutation():
    entry, given = _entry(), list(reversed(_choices()))
    before = deepcopy((entry, given))
    validated = control_design.validate(entry, given)

    assert [outer["box"] for outer in validated] == BOXES
    assert [item["id"] for item in validated[2]["items"]] == ["period_heading", "period_day", "period_week"]
    assert (entry, given) == before
    validated[2]["items"][0]["label"]["typography"]["fontSize"] = "30pt"
    assert given[0]["items"][0]["label"]["typography"]["fontSize"] == "10pt"


def test_duplicate_measured_parent_boxes_require_one_interpretation():
    entry = _entry([BOXES[0], BOXES[0]])
    assert len(control_design.validate(entry, [_choices()[0]])) == 1


@pytest.mark.parametrize("given", [None, {}, [], _choices()[:1], [_choices()[0], _choices()[0]], [{"box": BOXES[0], "items": [], "unknown": True}]])
def test_missing_or_duplicate_outer_interpretation_is_refused(given):
    entry = _entry()
    before = deepcopy(entry)
    with pytest.raises(ProjectError, match="--design"):
        control_design.validate(entry, given)
    assert entry == before


@pytest.mark.parametrize(
    ("key", "wrong"),
    [
        ("id", "invalid identifier"),
        ("kind", "slider"),
        ("box", [0, 0, 70, 70]),
        ("box", [True, 10, 60, 60]),
        ("radius", True),
        ("radius", -1),
        ("radius", 26),
        ("shadow", 1),
        ("state", "hover"),
        ("action", None),
        ("label", None),
    ],
)
def test_invalid_child_identity_geometry_or_state_is_refused(key, wrong):
    given = _choices()
    given[1]["items"][0][key] = wrong
    if key == "label":
        given[1]["items"][0]["icon"] = None
    with pytest.raises(ProjectError, match="--design"):
        control_design.validate(_entry(), given)


def test_identifiers_are_unique_across_groups():
    given = _choices()
    given[2]["items"][1]["id"] = "restart"
    with pytest.raises(ProjectError, match="--design"):
        control_design.validate(_entry(), given)


@pytest.mark.parametrize(
    "change",
    [
        {"text": 12},
        {"box": [0, 0, 10, 10]},
        {"alignment": "justify"},
        {"typography": {**FONT, "fontFamily": "Arial"}},
        {"typography": {**FONT, "fontSize": "0pt"}},
    ],
)
def test_labels_require_valid_caption_glyph_box_and_supported_typography(change):
    given = _choices()
    given[1]["items"][0]["label"].update(change)
    with pytest.raises(ProjectError, match="--design"):
        control_design.validate(_entry(), given)


@pytest.mark.parametrize("change", [{"name": "inventedSymbol"}, {"box": [0, 0, 5, 5]}, {"size": 0}, {"size": True}, {"weight": -1}, {"placement": "center"}])
def test_icons_require_native_identity_and_valid_measured_geometry(change):
    given = _choices()
    given[0]["items"][0]["icon"].update(change)
    with pytest.raises(ProjectError, match="--design"):
        control_design.validate(_entry(), given)


def test_custom_icon_placement_retains_the_ruler_measured_icon_position():
    entry = _entry()
    given = _choices()
    given[0]["items"][0]["icon"]["placement"] = "custom"
    entry["design"] = control_design.validate(entry, given)
    item = _items(control_styles.materialize(entry, _layer()))["details"]

    assert _props(item, "icon")["placement"] == "custom"
    assert _props(item, "icon")["iconSize"] == 20


@pytest.mark.parametrize(
    "binding",
    [{"type": "reset_filters"}, {"type": "page"}, {"type": "url", "target": "javascript:alert(1)"}, {"type": "clear_slicers", "target": "unexpected"}],
)
def test_action_binding_is_explicit_and_rejects_unsupported_or_incomplete_actions(binding):
    given = _choices()
    given[1]["items"][0]["action"]["binding"] = binding
    with pytest.raises(ProjectError, match="--design"):
        control_design.validate(_entry(), given)


def test_text_items_do_not_acquire_button_icons_or_actions():
    for key, value in (("label", None), ("icon", _choices()[0]["items"][0]["icon"]), ("action", {"intent": "navigate", "binding": {"type": "back"}})):
        given = _choices()
        given[2]["items"][0][key] = value
        with pytest.raises(ProjectError, match="--design"):
            control_design.validate(_entry(), given)


def test_suggestions_expose_visual_evidence_without_inventing_control_semantics():
    entry = _entry()
    entry["elements"][0]["items"][0]["parts"] = [{"box": [25, 25, 45, 45], "ink": "#B5E3F8"}]
    before = deepcopy(entry)
    suggested = control_design.suggest(entry)

    assert [item["box"] for item in suggested["value"]] == BOXES
    assert all(item["items"] == [] for item in suggested["value"])
    assert suggested["candidates"] == entry["elements"][0]["items"]
    assert suggested["uncertainties"] == ["control_design"] and entry == before
    with pytest.raises(ProjectError, match="--design"):
        control_design.validate(entry, suggested["value"])


def test_materialization_preserves_native_icon_colours_captions_grouping_and_observed_state():
    entry, image = _entry(), _layer()
    entry["design"] = control_design.validate(entry, _choices())
    before = deepcopy(entry), image.tobytes()
    records = control_styles.materialize(entry, image)
    items = _items(records)

    assert [len(group["items"]) for group in records] == [1, 1, 3]
    assert _props(items["details"], "icon")["shapeType"] == "information"
    assert _props(items["details"], "icon")["lineColor"] == {"solid": "#B5E3F8"}
    assert _props(items["details"], "fill")["fillColor"] == {"solid": "#335B80"}
    assert _props(items["restart"], "icon")["shapeType"] == "reset"
    assert items["restart"]["label"] == "Start again" and items["restart"]["label_style"]["color"] == "#F1F1F1"
    assert items["period_heading"]["kind"] == "text" and items["period_heading"]["label"] == "Granularity"
    assert items["period_week"]["state"] == "selected"
    assert _props(items["period_week"], "fill")["fillColor"] == {"solid": "#234D6F"}
    assert _props(items["period_day"], "fill")["fillColor"] == {"solid": "#FFFFFF"}
    assert all(
        value["properties"]["fillColor"] == {"solid": "#234D6F"} for value in items["period_week"]["objects"]["fill"] if "fillColor" in value["properties"]
    )
    assert all("text" not in value["properties"] for item in items.values() for value in item["objects"].get("text", []))
    assert (entry, image.tobytes()) == before


def test_reset_intent_does_not_silently_bind_to_clear_all_slicers():
    items = _items(_saved()["control_visuals"])
    reset = items["restart"]

    assert reset["intent"] == "reset_filters" and reset["binding"] is None
    assert "visualLink" not in reset["container"]


@pytest.mark.parametrize(
    "binding",
    [
        {"type": "clear_slicers"},
        {"type": "apply_slicers"},
        {"type": "back"},
        {"type": "page", "target": "Guide"},
        {"type": "bookmark", "target": "Initial"},
        {"type": "url", "target": "https://example.invalid/guide"},
    ],
)
def test_explicit_action_bindings_survive_staging_as_metadata(binding):
    entry = _entry()
    given = _choices()
    given[1]["items"][0]["action"]["binding"] = binding
    entry["design"] = control_design.validate(entry, given)
    item = _items(control_styles.materialize(entry, _layer()))["restart"]

    assert item["binding"] == binding
    assert "visualLink" not in item["container"]


def test_control_captions_remain_literal_source_wording_without_becoming_style_expressions():
    entry = _entry()
    given = _choices()
    given[1]["items"][0]["label"]["text"] = "Owner's {{view}}"
    entry["design"] = control_design.validate(entry, given)
    item = _items(control_styles.materialize(entry, _layer()))["restart"]

    assert item["label"] == "Owner's {{view}}"
    assert all("text" not in value["properties"] for value in item["objects"].get("text", []))


def test_explicit_label_colour_is_a_reviewed_override():
    entry = _entry()
    given = _choices()
    given[1]["items"][0]["label"]["typography"]["color"] = "#AABBCC"
    entry["design"] = control_design.validate(entry, given)

    assert _items(control_styles.materialize(entry, _layer()))["restart"]["label_style"]["color"] == "#AABBCC"


def test_saved_control_visuals_are_read_without_pixel_measurement_or_recompilation(monkeypatch):
    entry = _saved()
    before = deepcopy(entry)

    def unexpected(*args, **kwargs):
        pytest.fail("saved control validation must not interpret image pixels")

    monkeypatch.setattr(control_styles, "materialize", unexpected)
    monkeypatch.setattr("spotultra.core.design.elements.look", unexpected)
    assert control_checks.problems(entry) == [] and entry == before


def test_design_and_measured_appearance_changes_invalidate_saved_visuals_but_timestamps_do_not():
    entry = _saved()
    entry["rendered_utc"] = "later"
    assert control_checks.problems(entry) == []
    entry["design"][1]["items"][0]["radius"] = 0
    assert "stale" in " ".join(control_checks.problems(entry))
    entry = _saved()
    entry["elements"][0]["items"][0]["fill"] = "#999999"
    assert "stale" in " ".join(control_checks.problems(entry))


def test_saved_visual_coverage_cannot_drop_a_group_child():
    entry = _saved()
    entry["control_visuals"][2]["items"].pop()
    assert control_checks.problems(entry)


def test_shared_layer_measurements_preserve_role_order_selection_and_saved_digests():
    from spotultra.commands.design.example import measurements
    from spotultra.commands.design.example.figures import checks as figure_checks
    from spotultra.commands.design.example.headers import checks as header_checks
    from spotultra.commands.design.example.headers import design as header_design
    from spotultra.commands.design.example.slicers import checks as slicer_checks
    from spotultra.commands.design.example.slicers import design as slicer_design
    from spotultra.commands.design.example.visuals import checks as visual_checks

    left = {"box": [0, 0, 9, 9], "fill": "first", "parts": [{"ink": "orange", "unused": True}]}
    right = {"box": [20, 0, 29, 9], "ink": "blue"}
    below = {"box": [0, 20, 9, 29]}
    entry = {"design": [], "names": {"logo": left["box"]}, "elements": [{"items": [below, right, left]}, {"items": [{**left, "fill": "second"}]}]}

    for select in (control_design.layer_elements, measurements.layer_elements, header_design.layer_elements, slicer_design.layer_elements):
        assert select(entry) == [left, right, below]
    for check in (control_checks, figure_checks, slicer_checks):
        assert check.fingerprint(entry) == "d44825f91ca7e36cbea92aea56e3027dfd5eaa73f7df9bd8f313952190d43faf"
    assert header_checks.fingerprint(entry) == "d0eae8c5c8ccb978dd5b9791e8ada0014749babe73667e21112fbd1de6d63bcd"
    assert visual_checks.fingerprint(entry) == "031acc57675e2b7502a7b4b1cbf624f6d07c424e980b4e39eed3bb06d9b85867"
