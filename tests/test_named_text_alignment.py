import pytest

from spotultra.commands.design.example import layout as example_layout
from spotultra.commands.design.example.visuals import styles as visual_styles
from spotultra.core.report import pbir
from spotultra.core.report.template import text_runs as template_text_runs

ROOM = {"element": [280, 10, 610, 31], "box": [270, 4, 620, 38], "fit": {"font_size": "18pt", "line_height": 33, "source_room": [270, 4, 620, 38]}}
WIDE = {"element": [273, 31, 1142, 65], "box": [221, 0, 2057, 86], "fit": {"font_size": "14pt", "line_height": 26, "source_room": [221, 0, 2057, 86]}}


@pytest.mark.parametrize(
    ("room", "alignment", "expected"),
    [
        (ROOM, None, (280, 4, 620, 38)),
        (ROOM, "left", (280, 4, 620, 38)),
        (ROOM, "center", (270, 4, 620, 38)),
        (ROOM, "right", (270, 4, 610, 38)),
        (WIDE, None, (273, 31, 2057, 86)),
        (WIDE, "center", (221, 31, 1193, 86)),
        (WIDE, "right", (221, 31, 1142, 86)),
    ],
)
def test_named_text_is_placed_at_its_glyphs_by_its_alignment(room, alignment, expected):
    placed = example_layout.placed(room, alignment)
    assert placed == expected
    left, _, right, _ = room["element"]
    if alignment == "center":
        assert placed[0] + placed[2] in (left + right, left + right - 1)


def test_alignment_is_read_from_the_named_roles_typography():
    target = {"typography": {"title": {"fontSize": "18pt", "alignment": "center"}, "subtitle": {"fontSize": "10pt"}}}
    assert example_layout.alignment(target, "title") == "center"
    assert example_layout.alignment(target, "subtitle") is None and example_layout.alignment({}, "title") is None


def test_alignment_is_a_text_style_that_aligns_the_paragraph_and_stays_out_of_the_run():
    style = {"fontFamily": "Arial, sans-serif", "fontSize": "18pt", "fontWeight": "bold", "transform": "none", "character_spacing": "", "alignment": "center"}
    assert template_text_runs.text_run_problems(style, require_typography=True) == []
    assert template_text_runs.text_run_problems({**style, "alignment": "middle"}, require_typography=True) == [".alignment` must be:\nleft\ncenter\nright"]
    assert "alignment" not in pbir.run("Overview", style)["textStyle"]


@pytest.mark.parametrize(
    ("ink", "surface", "unreadable"), [("#FFFFFF", "#FFFFFF", True), ("#F4F4F4", "#FFFFFF", True), ("#3A3A3A", "#FFFFFF", False), ("#FFFFFF", "#00838F", False)]
)
def test_a_label_colour_too_close_to_its_panel_is_unreadable(ink, surface, unreadable):
    assert visual_styles._unreadable(ink, surface) is unreadable
