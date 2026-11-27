import types

from slicer_test_support import MODES, _canvas, _choice, _properties, _role, _stage
from visual_factory_test_support import _factory

from spotultra.commands.design.example.slicers import checks as slicer_checks
from spotultra.commands.design.example.slicers import design as slicer_design
from spotultra.commands.design.example.slicers import styles as slicer_styles
from spotultra.core.report import pbir
from spotultra.core.report.layout import Box
from spotultra.core.report.page import page_writer


def _materialized(choice):
    entry = _stage(choice)
    entry["design"] = slicer_design.validate(entry, entry["design"], MODES)
    entry["slicer_styles"] = slicer_styles.materialize(entry, _canvas(), MODES)
    entry["slicer_styles_source"] = slicer_checks.fingerprint(entry)
    return entry


def test_a_header_above_its_input_stays_the_slicers_own_header_and_recorded_padding_replaces_the_default():
    entry = _materialized(_choice())
    style = entry["slicer_styles"][0]["style"]
    assert "label" not in style and _properties(style, "header")["show"] is True
    assert style["container"]["padding"] == [{"properties": {"left": 0, "top": 0, "right": 0, "bottom": 0}}]
    assert slicer_checks.problems(entry, MODES) == []


def test_a_header_beside_its_input_becomes_a_label_with_a_headerless_slicer():
    choice = {
        **_choice(),
        "header": _role([15, 47, 80, 66], fontWeight="bold"),
        "items": {"box": [90, 40, 290, 80], "text": _role([95, 47, 130, 66]), "radius": 0},
    }
    entry = _materialized(choice)
    style = entry["slicer_styles"][0]["style"]
    assert _properties(style, "header") == {"show": False}
    assert style["label"]["box"] == [15, 47, 80, 66] and style["label"]["input"] == [90, 40, 290, 80]
    assert style["label"]["style"]["fontSize"] == "12pt" and style["label"]["style"]["fontWeight"] == "bold"
    assert slicer_checks.problems(entry, MODES) == []


def _dropdown(header, items, padding=0, mode="Dropdown"):
    objects = {
        "data": [{"properties": {"mode": mode}}],
        "header": [{"properties": {"show": header is not None, **({"textSize": header} if header else {})}}],
        "items": [{"properties": {"textSize": items}}],
    }
    return {
        "visualType": "slicer",
        "objects": pbir.styled(objects),
        "visualContainerObjects": pbir.styled({"padding": [{"properties": {"top": padding, "bottom": padding}}]}),
    }


def test_a_dropdown_needs_room_for_its_header_and_input_at_their_font_sizes(project_dir):
    factory = _factory(project_dir)
    fit = factory.theme.fit
    assert factory.slicer_height(_dropdown(8, 8)) == round(fit["pt_px"] * 8 * (fit["slicer_header_em"] + fit["slicer_input_em"]))
    assert factory.slicer_height(_dropdown(8, 8, padding=4)) == factory.slicer_height(_dropdown(8, 8)) + 8
    assert factory.slicer_height(_dropdown(None, 8)) == round(fit["pt_px"] * 8 * fit["slicer_input_em"])
    assert factory.slicer_height(_dropdown(8, 8, mode="Basic")) is None
    assert factory.slicer_height({"visualType": "advancedSlicerVisual", "objects": {}}) is None


def _room(project_dir, box, others, height=500):
    factory = _factory(project_dir)
    page = page_writer.PageWriter.__new__(page_writer.PageWriter)
    page.factory, page.frame, page.spec = factory, types.SimpleNamespace(height=height), {"name": "Overview"}
    return page_writer.PageWriter._slicer_room(page, box, _dropdown(8, 8), others, "Region"), factory.notes, factory.slicer_height(_dropdown(8, 8))


def test_a_short_dropdown_slot_grows_into_clear_space_below_then_above_and_never_into_a_neighbour(project_dir):
    box = Box(6, 44, 96, 30)
    grown, notes, needed = _room(project_dir, box, [Box(6, 92, 96, 38), Box(200, 0, 300, 400)])
    assert grown == Box(6, 44, 96, needed) and not notes
    grown, notes, _ = _room(project_dir, box, [Box(6, 78, 96, 38), Box(6, 0, 96, 30)])
    assert (grown.y, grown.bottom) == (44 - (needed - 34), 78) and grown.height == needed and not notes
    roomy = Box(6, 44, 96, needed + 5)
    assert _room(project_dir, roomy, [])[0] == roomy


def test_a_dropdown_with_no_clear_space_keeps_its_slot_and_the_build_says_the_input_may_be_cut(project_dir):
    box = Box(6, 44, 96, 30)
    grown, notes, needed = _room(project_dir, box, [Box(6, 74, 96, 38), Box(6, 0, 96, 44)])
    assert grown == box
    assert len(notes) == 1 and f"about {needed}px" in notes[0] and "has 30px" in notes[0] and "'Region'" in notes[0]
