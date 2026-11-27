from copy import deepcopy

import pytest
from visual_test_support import staged_slicer

from spotultra.commands.design.example import choices
from spotultra.commands.design.example.slicers import design as slicer_design
from spotultra.errors import ProjectError

MODES = {"dropdown": "Dropdown", "list": "Basic", "buttons": {"visual": "advancedSlicerVisual"}}


def _item(box, fill="#FFFFFF", parts=None, **look):
    return {"box": box, "fill": fill, "around": "#FFFFFF", **look, **({"parts": parts} if parts is not None else {})}


def _entry(*items):
    return {"status": "captured", "elements": [{"region": [0, 0, 640, 400], "items": list(items)}]}


def test_two_different_navigation_buttons_require_a_visual_selection_but_accept_either_order():
    normal, selected = _item([10, 10, 110, 50]), _item([10, 60, 110, 100], "#224466", ink="#EEEEEE")
    entry = _entry(normal, selected)
    suggested = choices.suggest(entry, "navigation", MODES)
    assert suggested["value"] == {"normal": None, "selected": None}
    assert suggested["uncertainties"] == ["navigation_states", "unobserved_states"]
    entry["design"] = choices.validate(entry, "navigation", {"normal": normal["box"], "selected": selected["box"]}, MODES)
    assert choices.navigation(entry) == {
        "normal": {"fill": "#FFFFFF", "plain": True, "ink": None, "outline": None},
        "selected": {"fill": "#224466", "plain": False, "ink": "#EEEEEE", "outline": None},
    }
    reversed_choice = choices.validate(entry, "navigation", {"normal": selected["box"], "selected": normal["box"]}, MODES)
    assert reversed_choice["selected"] == normal["box"]


def test_a_native_navigator_can_name_its_inner_parts_and_preserve_unobserved_states():
    buttons = [_item([10 + 60 * index, 10, 60 + 60 * index, 40], "#224466" if index == 0 else "#FFFFFF") for index in range(3)]
    navigator = _item([0, 0, 200, 50], parts=buttons)
    entry = _entry(navigator)
    proposed = choices.suggest(entry, "navigation", MODES)
    assert proposed["value"] == {"normal": buttons[1]["box"], "selected": buttons[0]["box"]}
    assert choices.candidates(entry) == [navigator, *buttons]
    entry["design"] = choices.validate(entry, "navigation", {"normal": None, "selected": buttons[0]["box"]}, MODES)
    assert choices.navigation(entry)["normal"] is None
    assert choices.validate(entry, "navigation", {"normal": None, "selected": None}, MODES) == {"normal": None, "selected": None}


def test_a_navigation_state_can_use_a_measured_sample_touching_its_parent_edge():
    label = _item([90, 15, 130, 35], ink="#222222")
    navigator = _item([10, 10, 210, 50], parts=[label])
    selected = {**_item([10, 10, 70, 50], "#224466", ink="#EEEEEE"), "parent": navigator["box"]}
    entry = {**_entry(navigator), "design_samples": [selected]}
    assert choices.candidates(entry) == [navigator, label, selected]
    assert choices.suggest(entry, "navigation", MODES)["candidates"] == [navigator, label, selected]
    entry["design"] = choices.validate(entry, "navigation", {"normal": label["box"], "selected": selected["box"]}, MODES)
    assert choices.navigation(entry)["selected"] == {"fill": "#224466", "plain": False, "ink": "#EEEEEE", "outline": None}
    assert choices.elements(entry) == [navigator]


def test_navigation_samples_are_deduplicated_after_measured_elements_and_parts():
    label = _item([90, 15, 130, 35], ink="#222222")
    navigator = _item([10, 10, 210, 50], parts=[label])
    sample = {**_item([10, 10, 70, 50], "#224466"), "parent": navigator["box"]}
    repeated_part = {**label, "fill": "#000000", "parent": navigator["box"]}
    entry = {**_entry(navigator), "design_samples": [repeated_part, sample, dict(sample)]}
    assert choices.candidates(entry) == [navigator, label, sample]


@pytest.mark.parametrize(
    "sample",
    [
        {"box": [10, 10, 70, 50], "parent": [0, 0, 240, 60]},
        {"box": [0, 10, 70, 50], "parent": [10, 10, 210, 50]},
        {"box": [10, 10, 220, 50], "parent": [10, 10, 210, 50]},
        {"box": [10, 10, 10, 50], "parent": [10, 10, 210, 50]},
        {"box": [True, 10, 70, 50], "parent": [10, 10, 210, 50]},
    ],
)
def test_stale_or_outside_navigation_samples_are_not_candidates(sample):
    navigator = _item([10, 10, 210, 50])
    entry = {**_entry(navigator), "design_samples": [sample]}
    assert choices.candidates(entry) == [navigator]
    with pytest.raises(ProjectError, match="--design"):
        choices.validate(entry, "navigation", {"normal": None, "selected": sample["box"]}, MODES)


@pytest.mark.parametrize(
    "given",
    [
        [],
        {"normal": None},
        {"normal": None, "selected": [0, 0, 1, 1]},
        {"normal": [10, 10, 110, 50], "selected": [10, 10, 110, 50]},
        {"normal": [True, 10, 110, 50], "selected": None},
    ],
)
def test_invalid_navigation_choices_leave_the_measured_input_unchanged(given):
    entry = _entry(_item([10, 10, 110, 50]))
    before = deepcopy(entry)
    with pytest.raises(ProjectError, match="--design"):
        choices.validate(entry, "navigation", given, MODES)
    assert entry == before


def test_slicer_choices_cover_each_element_once_in_reading_order_and_accept_custom_tile_alias():
    top, bottom = _item([10, 10, 210, 60]), _item([10, 80, 210, 200], "#EEEEEE")
    entry = _entry(bottom, top)
    given = [staged_slicer(bottom["box"], "buttons", layout={"rows": 2, "columns": 3, "gap": 4}), staged_slicer(top["box"])]
    accepted = choices.validate(entry, "slicer", given, MODES)
    assert [choice["box"] for choice in accepted] == [top["box"], bottom["box"]]
    assert accepted[1]["layout"] == given[0]["layout"]
    accepted[0]["box"][0] = 999
    assert top["box"][0] == 10 and given[1]["box"][0] == 10


@pytest.mark.parametrize(
    "given",
    [
        [],
        [{"box": [10, 10, 210, 60], "mode": "unknown"}],
        [{"box": [10, 10, 210, 60], "mode": "buttons"}],
        [{"box": [10, 10, 210, 60], "mode": "buttons", "layout": {"rows": True, "columns": 3, "gap": 4}}],
        [{"box": [10, 10, 210, 60], "mode": "buttons", "layout": {"rows": 2, "columns": 0, "gap": 4}}],
        [{"box": [10, 10, 210, 60], "mode": "buttons", "layout": {"rows": 2, "columns": 3, "gap": -1}}],
        [{"box": [10, 10, 210, 60], "mode": "dropdown", "layout": {"rows": 2, "columns": 3, "gap": 4}}],
        [{"box": [10, 10, 210, 60], "mode": None}, {"box": [10, 10, 210, 60], "mode": None}],
        [{"box": [10, 10, 210, 60], "mode": None, "extra": "ignored"}],
    ],
)
def test_invalid_slicer_design_is_refused(given):
    with pytest.raises(ProjectError, match="--design"):
        choices.validate(_entry(_item([10, 10, 210, 60])), "slicer", given, MODES)


@pytest.mark.parametrize("scale", [1, 2, 3])
def test_multirow_tile_suggestions_preserve_each_elements_own_grid_at_different_scales(scale):
    def panel(rows, columns, origin):
        left, top = origin
        parts = [
            _item([scale * value for value in [left + 10 + 60 * column, top + 10 + 40 * row, left + 60 + 60 * column, top + 40 + 40 * row]], outline="#BBBBBB")
            for row in range(rows)
            for column in range(columns)
        ]
        return _item([scale * value for value in [left, top, left + 20 + 60 * columns - 10, top + 20 + 40 * rows - 10]], parts=parts)

    first, second = panel(2, 3, (0, 0)), panel(3, 2, (250, 0))
    proposed = choices.suggest(_entry(first, second), "slicer", MODES)
    assert [item["mode"] for item in proposed["value"]] == ["buttons", "buttons"]
    assert [item["layout"] for item in proposed["value"]] == [
        {"rows": 2, "columns": 3, "gap": 10 * scale},
        {"rows": 3, "columns": 2, "gap": 10 * scale},
    ]


def test_tile_suggestion_ignores_a_different_sized_heading_and_estimates_available_columns():
    tiles = [_item([20 + 70 * index, 60, 80 + 70 * index, 100], outline="#C8C8C8") for index in range(4)]
    title = _item([20, 20, 90, 40], ink="#333333")
    panel = _item([10, 10, 590, 110], parts=[title, *tiles])
    assert slicer_design.tile_layout(panel) == {"rows": 1, "columns": 8, "gap": 10}
    assert slicer_design.tile_layout(_item([0, 0, 100, 40], parts=[title])) is None


def test_candidates_deduplicate_boxes_and_suggestions_leave_semantics_open_for_plain_slicers():
    item = _item([10, 10, 210, 60])
    entry = _entry({**item, "parts": [dict(item)]})
    assert choices.candidates(entry) == [entry["elements"][0]["items"][0]]
    proposed = choices.suggest(entry, "slicer", MODES)
    assert len(proposed["value"]) == 1
    assert proposed["value"][0]["box"] == item["box"]
    assert proposed["value"][0]["mode"] is None
    assert proposed["value"][0]["items"]["text"] is None
    assert "slicer_design" in proposed["uncertainties"]


def test_repeated_measurements_in_overlapping_regions_round_trip_as_one_slicer_choice():
    item = _item([10, 10, 210, 60])
    entry = _entry(item)
    entry["elements"].append({"region": [0, 0, 240, 80], "items": [dict(item)]})
    suggested = choices.suggest(entry, "slicer", MODES)["value"]
    assert len(suggested) == 1
    accepted = choices.validate(entry, "slicer", [staged_slicer(item["box"])], MODES)
    assert accepted[0]["box"] == item["box"]
    assert choices.validate(entry, "slicer", accepted, MODES) == accepted


def test_design_needs_a_captured_supported_layer():
    with pytest.raises(ProjectError, match="captured"):
        choices.validate({"status": "absent"}, "navigation", {"normal": None, "selected": None}, MODES)
    with pytest.raises(ProjectError, match="takes no design"):
        choices.validate(_entry(), "background", {}, MODES)
