import json

import pytest
from pbip_test_support import published_tree
from visual_test_support import template_rules

from spotultra.core import settings
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import slots, writer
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


def test_a_text_element_takes_the_clear_room_around_it_up_to_its_region_and_its_neighbours():
    region, title, logo, rule = (20, 20, 612, 100), (26, 29, 300, 56), (400, 24, 600, 60), (26, 70, 600, 72)

    assert slots.room(title, region, []) == region
    assert slots.room(title, region, [logo, rule]) == (20, 20, 400, 70)
    assert slots.room(rule, region, [title, logo]) == (20, 60, 612, 100)


@pytest.mark.parametrize(
    ("first", "second", "axis"),
    [
        ((12, 8, 180, 31), (12, 42, 140, 55), 1),
        ((20, 10, 160, 25), (30, 25, 170, 40), 1),
        ((22, 14, 155, 34), (18, 35, 180, 51), 1),
        ((20, 25, 80, 45), (91, 20, 170, 50), 0),
        ((18, 15, 71, 45), (72, 20, 175, 55), 0),
        ((15, 20, 70, 48), (70, 24, 180, 56), 0),
    ],
)
def test_flexible_text_boxes_share_the_gap_without_overlapping(first, second, axis):
    bounds = (0, 0, 240, 100)
    shared = {first, second}
    left = slots.room(first, bounds, [second], shared)
    right = slots.room(second, bounds, [first], shared)

    assert left[axis + 2] == right[axis] == (first[axis + 2] + second[axis]) // 2
    for original, expanded in ((first, left), (second, right)):
        assert bounds[0] <= expanded[0] <= original[0] < original[2] <= expanded[2] <= bounds[2]
        assert bounds[1] <= expanded[1] <= original[1] < original[3] <= expanded[3] <= bounds[3]


def test_shared_text_room_keeps_fixed_neighbours_at_their_actual_edges():
    bounds = (10, 0, 250, 100)
    title, subtitle, logo, rule = (20, 10, 160, 29), (20, 40, 170, 55), (190, 8, 240, 60), (10, 80, 240, 82)
    shared = {title, subtitle}

    assert slots.room(title, bounds, [subtitle, logo, rule], shared) == (10, 0, 190, 34)
    assert slots.room(subtitle, bounds, [title, logo, rule], shared) == (10, 34, 190, 80)


def test_shared_text_in_a_grid_stays_disjoint_and_contains_each_original():
    bounds = (0, 0, 240, 120)
    originals = [(12, 10, 90, 30), (103, 12, 210, 32), (14, 47, 88, 62), (105, 49, 208, 64)]
    rooms = [slots.room(box, bounds, [other for other in originals if other != box], set(originals)) for box in originals]

    for original, expanded in zip(originals, rooms, strict=True):
        assert expanded[0] <= original[0] < original[2] <= expanded[2]
        assert expanded[1] <= original[1] < original[3] <= expanded[3]
    for index, first in enumerate(rooms):
        for second in rooms[index + 1 :]:
            assert first[2] <= second[0] or second[2] <= first[0] or first[3] <= second[1] or second[3] <= first[1]


def test_nested_slicer_paints_above_its_panel_without_changing_tab_order(project_dir, tmp_path):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    template = settings.report_template(catalog_roots.catalog_root())
    template["layout"]["slots"] = [
        {"role": "slicer", "x": 150, "y": 100, "width": 150, "height": 70},
        {"role": "slicer", "x": 720, "y": 100, "width": 160, "height": 70},
        {"role": "visual", "x": 50, "y": 100, "width": 630, "height": 340},
    ]
    page = {"name": "Overview", "slicers": ["Customer[Segment]", "Order[Shipped]"], "visuals": [{"table": "Revenue", "values": ["Revenue"]}]}
    result = writer.write({"name": "Layered report", "pages": [page]}, model, tmp_path / "build", template, "test")
    containers = [json.loads(path.read_text()) for path in published_tree(result["folder"], tmp_path).rglob("visual.json")]
    nested, unrelated, table = sorted(containers, key=lambda item: item["name"])
    assert [item["visual"]["visualType"] for item in (nested, unrelated, table)] == ["slicer", "slicer", "tableEx"]
    assert [item["position"]["tabOrder"] for item in (nested, unrelated, table)] == [100, 200, 300]
    assert [item["position"]["z"] for item in (nested, unrelated, table)] == [300, 200, 100]


def test_paint_order_handles_multiple_levels_and_ignores_disjoint_or_partially_overlapping_slots():
    button = Box(80, 80, 40, 20)
    outside = Box(500, 100, 40, 30)
    outer = Box(10, 10, 400, 250)
    inner = Box(50, 50, 150, 100)
    partial = Box(0, 0, 40, 40)
    boxes = [button, outside, outer, inner, partial]
    assert slots.paint_order(boxes, [2, 3]) == [3, 1, 0, 2, 4]
    assert slots.paint_order([outer, inner, button, partial], [0, 1]) == [0, 1, 2, 3]


def test_overlay_over_two_intersecting_panels_stays_above_both():
    overlay = Box(150, 90, 150, 40)
    left = Box(50, 60, 300, 200)
    right = Box(100, 70, 400, 150)
    sibling = Box(160, 135, 100, 40)
    ordered = slots.paint_order([overlay, sibling, left, right], [2, 3])
    assert ordered[0] < ordered[1]
    assert min(ordered[:2]) > max(ordered[2:])
