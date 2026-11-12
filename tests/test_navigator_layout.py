import pytest

from spotultra.commands.design.example import choices as example_choices
from spotultra.commands.design.templates import from_example
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.model import spec as model_spec
from spotultra.core.report.fields import Fields
from spotultra.core.report.layout import Box
from spotultra.core.report.theme import Theme
from spotultra.core.report.visuals.factory import VisualFactory


@pytest.mark.parametrize(
    ("slot", "normal", "selected", "expected"),
    [
        ({"width": 236, "height": 526}, [0, 212, 236, 292], [0, 120, 236, 205], {"orientation": 1, "rowCount": 6, "cellPadding": 7}),
        ({"width": 236, "height": 526}, [0, 212, 236, 292], None, {"orientation": 1, "rowCount": 6, "cellPadding": 0}),
        ({"width": 600, "height": 40}, [0, 0, 90, 40], [100, 0, 190, 40], {"orientation": 0, "columnCount": 6, "cellPadding": 10}),
        ({"width": 600, "height": 40}, [0, 0, 90, 40], [400, 0, 490, 40], {"orientation": 0, "columnCount": 6, "cellPadding": 0}),
        ({"width": 80, "height": 40}, [0, 0, 300, 40], None, {"orientation": 0, "columnCount": 1, "cellPadding": 0}),
    ],
)
def test_sampled_buttons_give_the_navigator_its_direction_cell_count_and_gap(slot, normal, selected, expected):
    assert from_example._navigation_grid(slot, [box for box in (normal, selected) if box]) == expected


def test_a_navigator_without_sampled_buttons_still_records_its_direction():
    assert from_example._navigation_grid({"width": 236, "height": 526}, []) == {"orientation": 1}
    assert from_example._navigation_grid({"width": 600, "height": 40}, []) == {"orientation": 0}


@pytest.mark.parametrize(("fill", "plain"), [("#DEDFFD", False), ("#EAE9FA", True), ("#ECEBFB", True), ("#8E8E99", False)])
def test_a_fill_the_ruler_would_see_against_its_surround_is_kept(fill, plain):
    look = example_choices._look({"box": [0, 0, 10, 10], "fill": fill, "around": "#ECEBFB", "ink": "#222130"})
    assert look["plain"] is plain and "box" not in look


def _factory(project_dir, layout=None):
    template = catalog_packaged.shipped_report_template()
    if layout:
        template["styles"]["navigation"]["objects"]["layout"] = [{"properties": layout}]
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template["rules"])
    theme = Theme.from_data(template["theme"], template["layout"], power_bi=template["power-bi-theme"], styles=template["styles"])
    return VisualFactory(theme, Fields(model), template["visuals"], template["rules"])


def _layout(visual):
    return {key: value["expr"]["Literal"]["Value"] for entry in visual["objects"].get("layout", []) for key, value in entry["properties"].items()}


def test_a_navigator_emits_the_layout_its_template_records(project_dir):
    box = Box(0, 120, 236, 526)
    plain = _factory(project_dir)
    assert _layout(plain.navigation(box)) == {} and plain.navigation_room(box, 3) == box
    stacked = _factory(project_dir, {"orientation": 1})
    assert _layout(stacked.navigation(box)) == {"orientation": "1D"} and stacked.navigation_room(box, 3) == box


def test_fewer_pages_than_sampled_buttons_keep_the_sampled_button_size(project_dir):
    factory = _factory(project_dir, {"orientation": 1, "rowCount": 6, "cellPadding": 7})
    box = Box(0, 120, 236, 526)
    assert _layout(factory.navigation(box)) == {"orientation": "1D", "cellPadding": "7D"}
    assert factory.navigation_room(box, 3) == Box(0, 120, 236, 3 * 81 + 2 * 7)
    assert factory.navigation_room(box, 6) == box and factory.navigation_room(box, 9) == box
    across = _factory(project_dir, {"orientation": 0, "columnCount": 6, "cellPadding": 10})
    wide = Box(10, 0, 600, 40)
    assert _layout(across.navigation(wide)) == {"orientation": "0D", "cellPadding": "10D"}
    assert across.navigation_room(wide, 2) == Box(10, 0, 2 * 91 + 10, 40)
