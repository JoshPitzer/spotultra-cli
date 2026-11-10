from spotultra.core.report import slots
from spotultra.core.report.layout import Box

PANEL = slots.Slot("visual", Box(20, 100, 600, 300))


def test_a_row_of_narrow_slots_across_a_panel_reserves_the_room_above_its_content():
    row = [slots.Slot("control", Box(30 + 120 * index, 110, 100, 30)) for index in range(5)]

    assert slots.nested(PANEL, [PANEL, *row]) == row
    assert slots.reserved(PANEL, row) == {"top": 50}


def test_a_narrow_slot_in_a_corner_reserves_nothing():
    corner = [slots.Slot("control", Box(500, 110, 100, 30))]

    assert slots.reserved(PANEL, corner) == {}


def test_a_wide_slot_reserves_the_side_of_the_panel_it_sits_in():
    upper, lower = slots.Slot("control", Box(30, 110, 580, 30)), slots.Slot("control", Box(30, 360, 580, 30))

    assert slots.reserved(PANEL, [upper, lower]) == {"top": 50, "bottom": 50}


def test_slots_stay_where_they_were_recorded_and_the_margin_is_what_the_nearest_keeps():
    rail, card = (0, 218, 181, 261), (204, 100, 520, 313)
    found = slots.arranged((1920, 1076), {"navigation": [rail], "figure": [card]})

    assert found["canvas"] == {"width": 1920, "height": 1076, "margin": 0}
    assert [(slot["x"], slot["width"]) for slot in found["slots"]] == [(0, 181), (204, 316)]
    assert slots.problems(found["slots"], found["canvas"]) == []


def test_the_margin_is_the_distance_every_slot_keeps_from_the_side():
    found = slots.arranged((1280, 720), {"figure": [(24, 100, 400, 200)], "visual": [(30, 220, 1250, 600)]})

    assert found["canvas"]["margin"] == 24 and [(slot["x"], slot["width"]) for slot in found["slots"]] == [(24, 376), (30, 1220)]
