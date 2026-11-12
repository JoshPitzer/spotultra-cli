from copy import deepcopy

import pytest
from PIL import Image, ImageDraw

from spotultra.commands.design.example.visuals import checks as visual_checks
from spotultra.commands.design.example.visuals import design as visual_design
from spotultra.commands.design.example.visuals import styles as visual_styles
from spotultra.errors import ProjectError

FONT = {"fontFamily": "Arial, sans-serif", "fontSize": "12pt", "fontWeight": "normal", "transform": "none", "character_spacing": ""}
PANELS = [[10, 10, 220, 230], [240, 10, 450, 230]]


def _role(box, background=False, **style):
    return {"box": box, "alignment": "left", "typography": {**FONT, **style}, **({"background": None, "outline": None} if background else {})}


def _choice(box=None, kind="chart"):
    box = box or PANELS[0]
    left, top, right, bottom = box
    title = _role([left + 10, top + 10, right - 10, top + 30], fontWeight="bold")
    return {
        "box": list(box),
        "kind": kind,
        "visual": "bar" if kind == "chart" else "table" if kind == "grid" else "scatter",
        "palette": [],
        "surface": {"background": [left + 1, bottom - 10, right - 1, bottom - 1], "border": None, "radius": 3, "shadow": False, "padding": 6},
        "title": title,
        "subtitle": None,
        "chart": {
            "marks": {"transparency": 0, "border": False, "gradient": False},
            "axis": _role([left + 10, bottom - 30, left + 45, bottom - 12], fontSize="9pt"),
            "legend": None,
            "labels": {**_role([left + 30, top + 80, left + 70, top + 100], fontSize="10pt"), "position": "InsideCenter"},
        }
        if kind == "chart"
        else None,
        "grid": {
            "header": _role([left + 10, top + 45, left + 95, top + 65], True, fontWeight="bold"),
            "values": _role([left + 10, top + 80, left + 95, top + 100], True, fontSize="10pt"),
            "alternate": None,
            "total": None,
            "lines": {"horizontal": [left + 10, top + 110, right - 10, top + 111], "vertical": None, "width": 1},
            "heatmap": False,
            "columns": [],
        }
        if kind == "grid"
        else None,
    }


def _stage(boxes=None):
    return {"status": "captured", "elements": [{"region": [0, 0, 460, 240], "items": [{"box": list(box)} for box in boxes or PANELS]}]}


def _canvas():
    image = Image.new("RGBA", (460, 240), "#101010")
    draw = ImageDraw.Draw(image)
    for box in PANELS:
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="#FDFCFB")
    for choice in (_choice(), _choice(PANELS[1], "grid")):
        roles = [choice["title"]]
        roles += [choice["chart"][key] for key in ("axis", "legend", "labels")] if choice["chart"] else [choice["grid"]["header"], choice["grid"]["values"]]
        for role in roles:
            if role:
                box = role["box"]
                draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="#172A3B")
    draw.rectangle((250, 120, 439, 120), fill="#CCDDEE")
    return image


def _compiled():
    entry = _stage()
    entry["design"] = [_choice(), _choice(PANELS[1], "grid")]
    entry["visual_styles"] = visual_styles.materialize(entry, _canvas())
    entry["visual_styles_source"] = visual_checks.fingerprint(entry)
    return entry


def _props(style, group, container=False):
    return style["container" if container else "objects"][group][0]["properties"]


def test_design_covers_all_panels_once_in_reading_order_without_input_mutation():
    entry = _stage()
    choices = [_choice(PANELS[1], "grid"), _choice()]
    before = deepcopy((entry, choices))
    accepted = visual_design.validate(entry, choices)
    assert [item["box"] for item in accepted] == PANELS
    assert (entry, choices) == before
    accepted[0]["title"]["typography"]["fontSize"] = "45pt"
    assert choices[1]["title"]["typography"]["fontSize"] == "12pt"


@pytest.mark.parametrize("given", [None, {}, [], [_choice()], [_choice(), _choice()], [{**_choice(), "unknown": 1}, _choice(PANELS[1], "grid")]])
def test_missing_duplicate_or_unknown_designs_are_refused(given):
    with pytest.raises(ProjectError, match="--design"):
        visual_design.validate(_stage(), given)


@pytest.mark.parametrize(
    ("part", "key", "value"),
    [
        ("surface", "background", [0, 0, 30, 30]),
        ("surface", "border", [True, 10, 20, 20]),
        ("surface", "radius", 106),
        ("surface", "radius", -1),
        ("surface", "padding", 2.5),
        ("surface", "shadow", 1),
        ("title", "box", None),
        ("title", "alignment", "justify"),
    ],
)
def test_invalid_surface_and_text_geometry_is_refused(part, key, value):
    choice = _choice()
    choice[part][key] = value
    with pytest.raises(ProjectError, match="--design"):
        visual_design.validate(_stage([PANELS[0]]), [choice])


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("fontFamily", "Arial"),
        ("fontSize", "0pt"),
        ("fontWeight", "600"),
        ("color", "#123456"),
        ("transform", "upper"),
        ("character_spacing", " "),
        ("textDecoration", "line-through"),
    ],
)
def test_unrepresentable_native_typography_is_refused(key, value):
    choice = _choice()
    choice["title"]["typography"][key] = value
    with pytest.raises(ProjectError, match="--design"):
        visual_design.validate(_stage([PANELS[0]]), [choice])


@pytest.mark.parametrize("transparency", [-1, 101, True, float("inf"), float("nan"), "50"])
def test_mark_transparency_must_be_finite_and_bounded(transparency):
    choice = _choice()
    choice["chart"]["marks"]["transparency"] = transparency
    with pytest.raises(ProjectError, match="transparency"):
        visual_design.validate(_stage([PANELS[0]]), [choice])


@pytest.mark.parametrize("key", ["border", "gradient"])
def test_mark_flags_require_explicit_booleans(key):
    choice = _choice()
    choice["chart"]["marks"][key] = 0
    with pytest.raises(ProjectError, match="true or false"):
        visual_design.validate(_stage([PANELS[0]]), [choice])


@pytest.mark.parametrize("key", ["legend", "labels"])
@pytest.mark.parametrize("position", [None, "middle", "inside", 1])
def test_observed_legend_and_labels_require_explicit_supported_positions(key, position):
    choice = _choice()
    choice["chart"][key] = {**_role([30, 60, 90, 80]), "position": position}
    with pytest.raises(ProjectError, match="position"):
        visual_design.validate(_stage([PANELS[0]]), [choice])
    choice["chart"][key].pop("position")
    with pytest.raises(ProjectError, match="position"):
        visual_design.validate(_stage([PANELS[0]]), [choice])


def test_label_and_legend_placements_and_measured_white_label_text_are_materialized():
    choice = _choice()
    choice["chart"]["legend"] = {**_role([130, 60, 200, 80]), "position": "Right"}
    entry = _stage([PANELS[0]])
    entry["design"] = [choice]
    image = _canvas()
    sample = choice["chart"]["labels"]["box"]
    ImageDraw.Draw(image).rectangle((sample[0], sample[1], sample[2] - 1, sample[3] - 1), fill="#FFFFFF")
    style = visual_styles.materialize(entry, image)[0]["style"]
    assert _props(style, "legend")["position"] == "Right"
    assert _props(style, "labels")["labelPosition"] == "InsideCenter"
    assert _props(style, "labels")["color"] == {"solid": "#FFFFFF"}


def test_family_requires_only_its_own_complete_appearance():
    choice = _choice()
    choice["grid"] = _choice(kind="grid")["grid"]
    with pytest.raises(ProjectError, match="null"):
        visual_design.validate(_stage([PANELS[0]]), [choice])
    choice["grid"] = None
    choice["chart"] = None
    with pytest.raises(ProjectError, match="chart appearance"):
        visual_design.validate(_stage([PANELS[0]]), [choice])


def test_plain_visuals_preserve_common_reviewed_appearance_without_inventing_chart_or_grid_properties():
    choice = _choice()
    choice.update(kind="plain", visual="scatter", chart=None)
    entry = _stage([PANELS[0]])
    entry["design"] = [choice]
    style = visual_styles.materialize(entry, _canvas())[0]["style"]
    assert style["kind"] == "plain" and style["objects"] == {}
    assert _props(style, "title", True)["fontColor"] == {"solid": "#172A3B"}
    assert _props(style, "border", True)["radius"] == 3
    assert style["gradient"] is False and style["heatmap"] is False and style["databars"] == []
    entry["visual_styles"] = [{"box": PANELS[0], "style": style}]
    entry["visual_styles_source"] = visual_checks.fingerprint(entry)
    assert visual_checks.problems(entry) == []
    choice["chart"] = _choice()["chart"]
    with pytest.raises(ProjectError, match="null"):
        visual_design.validate(entry, [choice])


@pytest.mark.parametrize("key", ["heatmap"])
def test_grid_effects_must_be_reviewed_and_boolean(key):
    choice = _choice(kind="grid")
    choice["grid"][key] = None
    with pytest.raises(ProjectError, match="true or false"):
        visual_design.validate(_stage([PANELS[0]]), [choice])
    choice["grid"].pop(key)
    with pytest.raises(ProjectError, match="grid appearance"):
        visual_design.validate(_stage([PANELS[0]]), [choice])


def test_suggestions_expose_candidates_without_inventing_design_decisions():
    entry = _stage()
    before = deepcopy(entry)
    suggested = visual_design.suggest(entry)
    assert [item["box"] for item in suggested["value"]] == PANELS
    assert all(item["kind"] is None and item["surface"] is None for item in suggested["value"])
    assert suggested["candidates"] == entry["elements"][0]["items"]
    assert suggested["uncertainties"] == ["visual_design"] and entry == before


def test_materialized_styles_preserve_reviewed_solid_marks_visibility_typography_and_panel_surface():
    entry = _stage()
    entry["design"] = [_choice(), _choice(PANELS[1], "grid")]
    before = deepcopy(entry)
    layer = _canvas()
    pixels = layer.tobytes()
    chart, grid = (item["style"] for item in visual_styles.materialize(entry, layer))
    assert _props(chart, "dataPoint") == {"fillTransparency": 0, "borderShow": False, "borderColorMatchFill": True}
    assert _props(chart, "legend") == {"show": False}
    assert _props(chart, "title", True)["fontColor"] == {"solid": "#172A3B"}
    assert _props(chart, "title", True)["fontSize"] == 12 and _props(chart, "title", True)["bold"] is True
    assert _props(chart, "subTitle", True) == {"show": False}
    assert _props(chart, "background", True) == {"show": True, "transparency": 0, "color": {"solid": "#FDFCFB"}}
    assert _props(chart, "border", True) == {"show": False, "radius": 3}
    assert _props(chart, "dropShadow", True) == {"show": False}
    assert chart["container"]["padding"] == [{"properties": {"left": 6, "top": 6, "right": 6, "bottom": 6}, "selector": {"id": "default"}}]
    assert chart["gradient"] is False and grid["heatmap"] is False and grid["databars"] == []
    assert _props(grid, "columnHeaders")["fontColor"] == {"solid": "#172A3B"}
    assert _props(grid, "grid")["gridHorizontalColor"] == {"solid": "#CCDDEE"}
    assert _props(grid, "grid")["gridVertical"] is False
    assert entry == before and pixels == layer.tobytes()


def test_selected_samples_define_colors_and_explicit_alternating_rows_and_totals():
    choice = _choice(PANELS[1], "grid")
    choice["grid"]["header"]["background"] = [241, 11, 449, 15]
    choice["grid"]["values"]["background"] = [241, 20, 245, 100]
    choice["grid"]["alternate"] = [241, 130, 449, 135]
    choice["grid"]["total"] = _role([250, 180, 350, 200], True, fontWeight="bold")
    choice["grid"].update(
        heatmap=True,
        columns=[
            {"index": 2, "type": "number", "databars": {"positive": [240, 10, 450, 11], "negative": None, "axis": None, "hide_text": False, "reverse": False}}
        ],
    )
    choice["surface"].update(
        border=[240, 10, 450, 11],
        shadow={
            "evidence": [450, 220, 456, 230],
            "position": "Outer",
            "color": "#000000",
            "angle": 90,
            "blur": 2,
            "distance": 1,
            "spread": 0,
            "transparency": 90,
        },
    )
    entry = _stage([PANELS[1]])
    entry["design"] = [choice]
    image = _canvas()
    draw = ImageDraw.Draw(image)
    for sample, color in [
        (choice["grid"]["header"]["background"], "#AABBCC"),
        (choice["grid"]["values"]["background"], "#DDCCBB"),
        (choice["grid"]["alternate"], "#EEEEDD"),
        (choice["surface"]["border"], "#010203"),
    ]:
        draw.rectangle((sample[0], sample[1], sample[2] - 1, sample[3] - 1), fill=color)
    style = visual_styles.materialize(entry, image)[0]["style"]
    assert _props(style, "columnHeaders")["backColor"] == {"solid": "#AABBCC"}
    assert _props(style, "values")["backColorPrimary"] == {"solid": "#DDCCBB"}
    assert _props(style, "values")["backColorSecondary"] == {"solid": "#EEEEDD"}
    assert _props(style, "total")["totals"] is True and _props(style, "total")["bold"] is True
    assert _props(style, "border", True)["color"] == {"solid": "#010203"}
    assert _props(style, "dropShadow", True)["show"] is True
    assert style["heatmap"] is True and style["databars"][0]["index"] == 2


def test_saved_styles_validate_without_recompiling_or_reading_pixels(monkeypatch):
    entry = _compiled()
    before = deepcopy(entry)
    monkeypatch.setattr(visual_styles, "materialize", lambda *args: pytest.fail("compilation belongs to staging"))
    monkeypatch.setattr(visual_styles.elements, "look", lambda *args: pytest.fail("validation must not read pixels"))
    assert visual_checks.problems(entry) == [] and entry == before


def test_changed_design_or_measured_metadata_invalidates_styles_but_timestamps_do_not():
    entry = _compiled()
    entry["rendered_utc"] = "later"
    assert visual_checks.problems(entry) == []
    entry["design"][0]["chart"]["marks"]["border"] = True
    assert "stale" in " ".join(visual_checks.problems(entry))
    entry = _compiled()
    entry["elements"][0]["items"][0]["fill"] = "#000000"
    assert "stale" in " ".join(visual_checks.problems(entry))


@pytest.mark.parametrize("defect", ["missing", "coverage", "duplicate", "foreign", "objects", "kind", "gradient", "heatmap", "databars"])
def test_saved_styles_validate_coverage_native_structure_and_preserved_family_and_effects(defect):
    entry = _compiled()
    if defect == "missing":
        entry.pop("visual_styles")
    elif defect == "coverage":
        entry["visual_styles"].pop()
    elif defect == "duplicate":
        entry["visual_styles"].append(deepcopy(entry["visual_styles"][0]))
    elif defect == "foreign":
        entry["visual_styles"][0]["box"] = [0, 0, 10, 10]
    elif defect == "objects":
        entry["visual_styles"][0]["style"]["objects"] = []
    elif defect == "kind":
        entry["visual_styles"][0]["style"]["kind"] = "grid"
    else:
        entry["visual_styles"][0]["style"][defect] = True
    assert visual_checks.problems(entry)


def test_catalog_visual_identity_is_required_and_checked_against_its_family():
    entry = _stage([PANELS[0]])
    choice = _choice()
    registry = {
        "company_columns": {"visual": "clusteredColumnChart", "style": "chart"},
        "company_grid": {"visual": "tableEx", "style": "grid"},
    }
    for identity in (None, "", "bar", "company_grid"):
        choice["visual"] = identity
        with pytest.raises(ProjectError, match="visual"):
            visual_design.validate(entry, [choice], registry)
    choice["visual"] = "company_columns"
    accepted = visual_design.validate(entry, [choice], registry)
    assert accepted[0]["visual"] == "company_columns"
    assert visual_design.suggest(entry, registry)["visual_kinds"] == {
        "company_columns": {"family": "chart", "native": "clusteredColumnChart", "options": []},
        "company_grid": {"family": "grid", "native": "tableEx", "options": ["databars", "heatmap"]},
    }


def test_ordered_palettes_are_measured_independently_for_each_panel():
    choices = [_choice(), _choice(PANELS[1])]
    choices[0].update(visual="column", palette=[[15, 150, 25, 160]])
    choices[1].update(visual="donut", palette=[[245, 150, 255, 160], [260, 150, 270, 160]])
    entry = _stage()
    entry["design"] = choices
    image = _canvas()
    draw = ImageDraw.Draw(image)
    for box, color in zip([choices[0]["palette"][0], *choices[1]["palette"]], ["#EFBC20", "#A452BD", "#11C2CE"], strict=True):
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=color)
    styles = [item["style"] for item in visual_styles.materialize(entry, image)]
    assert [(item["visual"], item["palette"]) for item in styles] == [("column", ["#EFBC20"]), ("donut", ["#A452BD", "#11C2CE"])]
    entry["visual_styles"] = [{"box": box, "style": style} for box, style in zip(PANELS, styles, strict=True)]
    entry["visual_styles_source"] = visual_checks.fingerprint(entry)
    assert visual_checks.problems(entry) == []
    entry["visual_styles"][1]["style"]["palette"].pop()
    assert any("palette" in problem for problem in visual_checks.problems(entry))


@pytest.mark.parametrize("palette", [None, "#FFFFFF", [None], [[0, 0, 10, 10]], [[True, 10, 20, 20]]])
def test_palettes_require_only_measured_samples_inside_their_own_panel(palette):
    choice = _choice()
    choice["palette"] = palette
    with pytest.raises(ProjectError, match="palette"):
        visual_design.validate(_stage([PANELS[0]]), [choice])


def test_grid_palette_is_not_a_substitute_for_column_conditional_formatting():
    choice = _choice(kind="grid")
    choice["palette"] = [[15, 150, 25, 160]]
    with pytest.raises(ProjectError, match="conditional-formatting"):
        visual_design.validate(_stage([PANELS[0]]), [choice])


def _column(index=2, kind="number", **changes):
    return {
        "index": index,
        "type": kind,
        "databars": {"positive": [250, 140, 270, 150], "negative": None, "axis": None, "hide_text": False, "reverse": False},
        **changes,
    }


@pytest.mark.parametrize(
    "columns",
    [
        None,
        True,
        [{"index": 2, "type": "number"}],
        [_column(-1)],
        [_column(True)],
        [_column(1.5)],
        [_column(kind="currency")],
        [_column(kind="text")],
        [_column(kind="date")],
        [_column(), _column()],
        [_column(databars={})],
        [_column(databars={"positive": None, "negative": None, "axis": None, "hide_text": False, "reverse": False})],
        [_column(databars={"positive": [0, 0, 10, 10], "negative": None, "axis": None, "hide_text": False, "reverse": False})],
        [_column(databars={"positive": [250, 140, 270, 150], "negative": None, "axis": None, "hide_text": 1, "reverse": False})],
    ],
)
def test_grid_column_effects_require_valid_unique_indexes_and_explicit_samples(columns):
    choice = _choice(PANELS[1], "grid")
    choice["grid"]["columns"] = columns
    with pytest.raises(ProjectError, match="--design"):
        visual_design.validate(_stage([PANELS[1]]), [choice])


def test_only_selected_grid_columns_receive_compiled_data_bars():
    choice = _choice(PANELS[1], "grid")
    choice["grid"]["columns"] = [_column(index=3, databars=None), _column(), _column(index=0, kind="text", databars=None)]
    entry = _stage([PANELS[1]])
    entry["design"] = [choice]
    image = _canvas()
    ImageDraw.Draw(image).rectangle((250, 140, 269, 149), fill="#71C5EF")
    style = visual_styles.materialize(entry, image)[0]["style"]
    assert style["databars"] == [{"index": 2, "type": "number", "positive": "#71C5EF", "negative": None, "axis": None, "hide_text": False, "reverse": False}]
    entry["visual_styles"] = [{"box": PANELS[1], "style": style}]
    entry["visual_styles_source"] = visual_checks.fingerprint(entry)
    assert visual_checks.problems(entry) == []
    style["databars"][0]["index"] = 3
    assert any("column index" in problem for problem in visual_checks.problems(entry))


def test_absent_grid_outlines_suppress_native_rules_and_visible_rules_keep_their_own_color():
    choice = _choice(PANELS[1], "grid")
    choice["grid"]["header"]["outline"] = {"edges": ["bottom"], "color": [245, 115, 435, 116], "width": 1}
    choice["grid"]["total"] = _role([250, 180, 350, 200], True, fontWeight="bold")
    choice["grid"]["total"]["outline"] = {"edges": ["top"], "color": [245, 115, 435, 116], "width": 0.5}
    entry = _stage([PANELS[1]])
    entry["design"] = [choice]
    image = _canvas()
    ImageDraw.Draw(image).rectangle((245, 115, 434, 115), fill="#422BB7")
    style = visual_styles.materialize(entry, image)[0]["style"]
    assert _props(style, "columnHeaders")["outlineStyle"] == 4
    assert _props(style, "columnHeaders")["outlineColor"] == {"solid": "#422BB7"}
    assert _props(style, "total")["outlineStyle"] == 1
    assert _props(style, "total")["outlineWeight"] == 0.5
    assert _props(style, "values")["outlineStyle"] == 0
    assert _props(style, "rowHeaders")["outlineStyle"] == 0
    choice["grid"]["header"]["outline"] = None
    choice["grid"]["total"] = None
    disabled = visual_styles.materialize(entry, image)[0]["style"]
    assert all(_props(disabled, group)["outlineStyle"] == 0 for group in ("columnHeaders", "values", "rowHeaders", "total"))


@pytest.mark.parametrize(
    "outline",
    [
        {},
        {"edges": [], "color": [245, 115, 435, 116], "width": 1},
        {"edges": ["bottom", "bottom"], "color": [245, 115, 435, 116], "width": 1},
        {"edges": ["diagonal"], "color": [245, 115, 435, 116], "width": 1},
        {"edges": ["bottom"], "color": None, "width": 1},
        {"edges": ["bottom"], "color": [245, 115, 435, 116], "width": 0},
        {"edges": ["bottom"], "color": [245, 115, 435, 116], "width": True},
    ],
)
def test_grid_outline_choices_are_explicit_and_bounded(outline):
    choice = _choice(PANELS[1], "grid")
    choice["grid"]["header"]["outline"] = outline
    with pytest.raises(ProjectError, match="outline"):
        visual_design.validate(_stage([PANELS[1]]), [choice])


def test_chart_evidence_and_observed_legend_semantics_survive_staging():
    choice = _choice()
    choice.update(preview_component="bar_comparison", unrepresented=[{"feature": "striped marks", "box": [30, 75, 100, 88]}])
    choice["chart"]["legend"] = {**_role([20, 190, 160, 210]), "position": "BottomCenter", "binding": "series"}
    entry = _stage([choice["box"]])
    entry["design"] = [choice]
    entry["visual_styles"] = visual_styles.materialize(entry, _canvas())
    entry["visual_styles_source"] = visual_checks.fingerprint(entry)
    compiled = entry["visual_styles"][0]["style"]
    assert compiled["preview_component"] == "bar_comparison" and compiled["legend_binding"] == "series"
    assert compiled["unrepresented"] == choice["unrepresented"]
    from spotultra.commands.design.example import warning as example_warning

    record = {"targets": {"canvas-chart-area": {**entry, "regions": [choice["box"]]}}}
    warnings = example_warning.projection(record)["warning_details"]
    stated = [(warning["code"], warning["regions"]) for warning in warnings if warning["code"] != "text-size-mismatch"]
    assert stated == [("unrepresented-chart-feature", [[30, 75, 100, 88]])]
    assert visual_checks.problems(entry) == []
    choice["unrepresented"][0]["box"] = [0, 0, 100, 100]
    with pytest.raises(ProjectError, match="within its measured panel"):
        visual_design.validate(entry, [choice])
