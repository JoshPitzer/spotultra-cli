from copy import deepcopy

import pytest
from PIL import Image, ImageDraw

from spotultra.commands.design.example.slicers import checks as slicer_checks
from spotultra.commands.design.example.slicers import design as slicer_design
from spotultra.commands.design.example.slicers import styles as slicer_styles
from spotultra.errors import ProjectError

FONT = {"fontFamily": "Arial, sans-serif", "fontSize": "12pt", "fontWeight": "normal", "transform": "none", "character_spacing": ""}
BOX = [0, 0, 300, 120]
MODES = {"menu": "Dropdown", "range": "Between", "list": "Basic", "calendar": "RelativeDatePicker", "buttons": {"visual": "advancedSlicerVisual"}}


def _role(box, **style):
    return {"box": list(box), "alignment": "left", "typography": {**FONT, **style}}


def _choice():
    return {
        "box": list(BOX),
        "mode": "menu",
        "field_type": "text",
        "surface": {"background": None, "border": None, "radius": 0, "shadow": False, "padding": 0},
        "header": _role([15, 13, 80, 28], fontWeight="bold"),
        "items": {"box": [10, 40, 290, 80], "text": _role([15, 47, 50, 66]), "radius": 0},
        "slider": None,
    }


def _stage(*choices):
    return {
        "status": "captured",
        "elements": [{"region": list(BOX), "items": [{"box": list(BOX), "fill": "#FFFFFF", "ink": "#F0F4FD", "parts": []}]}],
        "design": list(choices) or [_choice()],
    }


def _canvas():
    image = Image.new("RGB", (300, 120), "#EFF2FA")
    draw = ImageDraw.Draw(image)
    draw.rectangle((17, 15, 30, 24), fill="#112233")
    draw.rectangle((10, 40, 289, 79), fill="#FFFFFF", outline="#778899")
    draw.rectangle((18, 50, 28, 62), fill="#445566")
    draw.rectangle((14, 99, 286, 102), fill="#554433")
    return image


def _properties(style, group, part="objects"):
    return style[part][group][0]["properties"]


def _saved():
    entry = _stage()
    entry["design"] = slicer_design.validate(entry, entry["design"], MODES)
    entry["slicer_styles"] = slicer_styles.materialize(entry, _canvas(), MODES)
    entry["slicer_styles_source"] = slicer_checks.fingerprint(entry)
    return entry


def test_complete_slicer_interpretation_is_independent_and_requires_exact_coverage():
    choice, entry = _choice(), _stage()
    before = deepcopy((entry, choice))
    accepted = slicer_design.validate(entry, [choice], MODES)
    assert (entry, choice) == before
    accepted[0]["header"]["typography"]["fontSize"] = "20pt"
    assert choice["header"]["typography"]["fontSize"] == "12pt"
    with pytest.raises(ProjectError, match="every current"):
        slicer_design.validate(entry, [], MODES)
    with pytest.raises(ProjectError, match="unique current"):
        slicer_design.validate(entry, [choice, choice], MODES)


@pytest.mark.parametrize("given", [None, {}, [{"box": BOX, "mode": "menu"}], [{**_choice(), "extra": True}]])
def test_incomplete_or_legacy_designs_are_refused(given):
    with pytest.raises(ProjectError, match="--design"):
        slicer_design.validate(_stage(), given, MODES)


@pytest.mark.parametrize(
    ("target", "key", "value"),
    [
        (None, "box", [True, 0, 300, 120]),
        (None, "mode", "unknown"),
        (None, "field_type", "integer"),
        ("surface", "background", [-1, 0, 1, 1]),
        ("surface", "border", [0, 0, 301, 1]),
        ("surface", "radius", True),
        ("surface", "radius", 61),
        ("surface", "padding", -1),
        ("surface", "shadow", 0),
        ("items", "box", [0, 0, 310, 80]),
        ("items", "radius", -1),
        ("items", "radius", 21),
        ("header", "alignment", "center"),
        ("header", "box", [0, 0, 0, 20]),
    ],
)
def test_invalid_surface_and_role_geometry_is_refused(target, key, value):
    choice = _choice()
    (choice[target] if target else choice)[key] = value
    with pytest.raises(ProjectError, match="--design"):
        slicer_design.validate(_stage(), [choice], MODES)


@pytest.mark.parametrize(
    "change",
    [
        {"fontFamily": "Arial"},
        {"fontSize": "0pt"},
        {"fontWeight": "600"},
        {"color": "#FFFFFF"},
        {"transform": "upper"},
        {"character_spacing": " "},
        {"textDecoration": "line-through"},
    ],
)
def test_unrepresentable_or_incomplete_typography_is_refused(change):
    choice = _choice()
    choice["items"]["text"]["typography"].update(change)
    with pytest.raises(ProjectError, match="--design"):
        slicer_design.validate(_stage(), [choice], MODES)


@pytest.mark.parametrize("field_type", [None, "text"])
def test_range_modes_need_explicit_date_or_number_semantics(field_type):
    choice = {**_choice(), "mode": "range", "field_type": field_type}
    with pytest.raises(ProjectError, match="date or number"):
        slicer_design.validate(_stage(), [choice], MODES)


def test_calendar_mode_requires_date_and_range_corners_cannot_be_silently_dropped():
    choice = {**_choice(), "mode": "calendar", "field_type": "number"}
    with pytest.raises(ProjectError, match="date field_type"):
        slicer_design.validate(_stage(), [choice], MODES)
    choice = {**_choice(), "mode": "range", "field_type": "date"}
    choice["items"]["radius"] = 2
    with pytest.raises(ProjectError, match="rounded input"):
        slicer_design.validate(_stage(), [choice], MODES)


def test_header_and_value_colors_are_measured_from_their_own_glyphs():
    entry, canvas = _stage(), _canvas()
    before, pixels = deepcopy(entry), canvas.tobytes()
    style = slicer_styles.materialize(entry, canvas, MODES)[0]["style"]

    assert style["mode"] == "menu" and style["field_type"] == "text"
    assert _properties(style, "header")["fontColor"] == {"solid": "#112233"}
    assert _properties(style, "header")["background"] == {"solid": "#EFF2FA"}
    assert _properties(style, "header")["bold"] is True
    assert _properties(style, "items")["fontColor"] == {"solid": "#445566"}
    assert _properties(style, "items")["background"] == {"solid": "#FFFFFF"}
    assert _properties(style, "items")["textSize"] == 12
    assert _properties(style, "dropdown")["borderRadius"] == 0
    assert _properties(style, "dropdown")["borderColor"] == {"solid": "#778899"}
    assert _properties(style, "background", "container") == {"show": False, "transparency": 100}
    assert _properties(style, "border", "container") == {"show": False, "radius": 0}
    assert _properties(style, "dropShadow", "container") == {"show": False}
    assert _properties(style, "padding", "container") == {"left": 0, "top": 0, "right": 0, "bottom": 0}
    assert entry == before and canvas.tobytes() == pixels


def test_date_and_number_inputs_keep_own_text_and_slider_appearance():
    choice = {**_choice(), "mode": "range", "field_type": "date", "slider": {"box": [14, 98, 287, 104]}}
    style = slicer_styles.materialize(_stage(choice), _canvas().convert("RGBA"), MODES)[0]["style"]
    for group in ("date", "numericInputStyle"):
        assert _properties(style, group)["fontColor"] == {"solid": "#445566"}
        assert _properties(style, group)["background"] == {"solid": "#FFFFFF"}
    assert _properties(style, "slider") == {
        "show": True,
        **{key: {"solid": "#554433"} for key in ("color", "handleFillColor", "handleBorderColor", "secondaryLineColor")},
    }
    choice["slider"] = None
    assert _properties(slicer_styles.materialize(_stage(choice), _canvas(), MODES)[0]["style"], "slider") == {"show": False}


def test_explicit_outer_surface_does_not_reuse_input_fill_or_inherited_shape():
    choice = _choice()
    choice["surface"] = {"background": [0, 0, 10, 10], "border": [10, 40, 290, 80], "radius": 8, "shadow": True, "padding": 3}
    choice["items"]["radius"] = 4
    style = slicer_styles.materialize(_stage(choice), _canvas(), MODES)[0]["style"]
    assert _properties(style, "background", "container") == {"show": True, "color": {"solid": "#EFF2FA"}, "transparency": 0}
    assert _properties(style, "border", "container") == {"show": True, "radius": 8, "color": {"solid": "#778899"}}
    assert _properties(style, "dropShadow", "container")["show"] is True
    assert _properties(style, "padding", "container")["left"] == 3
    assert _properties(style, "dropdown")["borderRadius"] == 4


def test_absent_header_and_deferred_choices_are_explicit():
    choice = {**_choice(), "header": None, "mode": None, "field_type": None}
    style = slicer_styles.materialize(_stage(choice), _canvas(), MODES)[0]["style"]
    assert "mode" not in style and "field_type" not in style
    assert _properties(style, "header")["show"] is False
    assert _properties(style, "title", "container")["show"] is False


def test_tiles_use_catalog_mode_alias_and_their_own_input_geometry_and_typography():
    choice = {**_choice(), "mode": "buttons", "layout": {"rows": 2, "columns": 3, "gap": 4}}
    choice["items"]["text"]["alignment"] = "center"
    choice["items"]["radius"] = 4
    style = slicer_styles.materialize(_stage(choice), _canvas(), MODES)[0]["style"]
    assert _properties(style, "layout")["rowCount"] == 2
    assert _properties(style, "layout")["columnCount"] == 3
    assert _properties(style, "value")["horizontalAlignment"] == "center"
    assert _properties(style, "fillCustom")["fillColor"] == {"solid": "#FFFFFF"}
    assert _properties(style, "shapeCustomRectangle")["rectangleRoundedCurve"] == 4
    assert _properties(style, "title", "container")["fontColor"] == {"solid": "#112233"}


@pytest.mark.parametrize("change", [{"layout": None}, {"layout": {"rows": 0, "columns": 2, "gap": 4}}, {"layout": {"rows": 2, "columns": 2, "gap": True}}])
def test_invalid_tile_layouts_are_refused(change):
    with pytest.raises(ProjectError, match="--design"):
        slicer_design.validate(_stage(), [{**_choice(), "mode": "buttons", **change}], MODES)


def test_suggestions_show_all_measured_parts_without_inventing_visual_decisions():
    entry = _stage()
    entry["elements"][0]["items"][0]["parts"] = [{"box": [15, 13, 80, 28], "ink": "#112233"}]
    suggestion = slicer_design.suggest(entry, MODES)
    assert suggestion["candidates"] == entry["elements"][0]["items"]
    assert suggestion["value"][0]["items"] == {"box": None, "text": None, "radius": None}
    assert suggestion["value"][0]["surface"]["radius"] is None
    assert suggestion["uncertainties"] == ["slicer_design"]


def test_saved_slicer_styles_validate_without_measurement_or_compilation(monkeypatch):
    entry = _saved()
    monkeypatch.setattr(slicer_styles, "materialize", lambda *args: pytest.fail("staged styles must be consumed"))
    monkeypatch.setattr(slicer_styles.elements, "look", lambda *args: pytest.fail("validation must not read pixels"))
    assert slicer_checks.problems(entry, MODES) == []


def test_design_or_measurements_stale_saved_styles_but_timestamps_do_not():
    entry = _saved()
    entry["rendered_utc"] = "later"
    assert slicer_checks.problems(entry, MODES) == []
    entry["design"][0]["surface"]["padding"] = 1
    assert "stale" in " ".join(slicer_checks.problems(entry, MODES))
    entry = _saved()
    entry["elements"][0]["items"][0]["ink"] = "#223344"
    assert "stale" in " ".join(slicer_checks.problems(entry, MODES))


@pytest.mark.parametrize("defect", ["missing", "duplicate", "foreign", "objects", "type", "mode"])
def test_saved_styles_require_exact_coverage_and_preserve_interpreted_semantics(defect):
    entry = _saved()
    if defect == "missing":
        entry.pop("slicer_styles")
    elif defect == "duplicate":
        entry["slicer_styles"].append(deepcopy(entry["slicer_styles"][0]))
    elif defect == "foreign":
        entry["slicer_styles"][0]["box"] = [1, 1, 30, 30]
    elif defect == "objects":
        entry["slicer_styles"][0]["style"]["objects"] = []
    elif defect == "type":
        entry["slicer_styles"][0]["style"]["field_type"] = "date"
    else:
        entry["slicer_styles"][0]["style"]["mode"] = "range"
    assert slicer_checks.problems(entry, MODES)
