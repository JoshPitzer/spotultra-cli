from copy import deepcopy

import pytest
from PIL import Image, ImageDraw

from spotultra.commands.design.example.figures import checks as figure_checks
from spotultra.commands.design.example.figures import design as figure_design
from spotultra.commands.design.example.figures import styles as figure_styles
from spotultra.errors import ProjectError

FONT = {"fontFamily": "Arial, sans-serif", "fontSize": "18pt", "fontWeight": "normal", "transform": "none", "character_spacing": ""}
CARDS = [[10, 10, 170, 210], [190, 10, 350, 210]]


def _role(box, alignment="left", **typography):
    return {"box": box, "alignment": alignment, "typography": {**FONT, **typography}}


def _choice(box=None, above=False):
    box = box or CARDS[0]
    left = box[0] + 15
    return {
        "box": list(box),
        "radius": 0,
        "shadow": False,
        "padding": 15,
        "spacing": 12,
        "vertical_alignment": "middle",
        "label_position": "aboveValue" if above else "belowValue",
        "value": _role([left, 100 if above else 40, left + 75, 130 if above else 70], fontWeight="bold"),
        "label": _role([left, 40 if above else 100, left + 120, 55 if above else 115], fontSize="11pt"),
    }


def _stage(boxes=None):
    return {
        "status": "captured",
        "elements": [{"region": [0, 0, 360, 240], "items": [{"box": list(box), "parts": []} for box in boxes or CARDS]}],
    }


def _canvas():
    image = Image.new("RGB", (360, 240), "#303030")
    draw = ImageDraw.Draw(image)
    for box, fill in zip(CARDS, ("#FAFAFA", "#DDEEFF"), strict=True):
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=fill)
    choices = [_choice(), _choice(CARDS[1], above=True)]
    for choice, colors in zip(choices, (("#112233", "#0066CC"), ("#223344", "#884422")), strict=True):
        for role, color in zip(("value", "label"), colors, strict=True):
            left, top, right, bottom = choice[role]["box"]
            draw.rectangle((left, top, right - 1, bottom - 1), fill=color)
    return image


def _props(style, group):
    return style["objects"][group][0]["properties"]


def test_figure_choices_cover_every_card_once_in_reading_order_without_mutation():
    entry = _stage()
    choices = [_choice(CARDS[1], above=True), _choice()]
    before = deepcopy((entry, choices))
    validated = figure_design.validate(entry, choices)

    assert [item["box"] for item in validated] == CARDS
    assert (entry, choices) == before
    validated[0]["value"]["typography"]["fontSize"] = "42pt"
    assert choices[1]["value"]["typography"]["fontSize"] == "18pt"


def test_repeated_measured_card_boxes_require_one_design_each():
    entry = _stage([CARDS[0], CARDS[0]])
    assert len(figure_design.validate(entry, [_choice()])) == 1


@pytest.mark.parametrize("wrong", [None, {}, [], [_choice()], [_choice(), _choice()], [{**_choice(), "extra": True}, _choice(CARDS[1], True)]])
def test_invalid_figure_coverage_or_schema_is_refused(wrong):
    entry = _stage()
    before = deepcopy(entry)
    with pytest.raises(ProjectError, match="--design"):
        figure_design.validate(entry, wrong)
    assert entry == before


@pytest.mark.parametrize(
    ("key", "wrong"),
    [
        ("box", [0, 0, 150, 150]),
        ("box", [True, 10, 170, 210]),
        ("radius", True),
        ("radius", -1),
        ("radius", 81),
        ("shadow", 0),
        ("padding", 1.5),
        ("spacing", -1),
        ("vertical_alignment", "center"),
        ("label_position", "left"),
        ("value", None),
    ],
)
def test_invalid_card_properties_are_refused(key, wrong):
    choice = _choice()
    choice[key] = wrong
    with pytest.raises(ProjectError, match="--design"):
        figure_design.validate(_stage([CARDS[0]]), [choice])


@pytest.mark.parametrize(
    "change",
    [
        {"box": [0, 20, 50, 40]},
        {"box": [25, 40, 25, 70]},
        {"alignment": "justify"},
        {"typography": {**FONT, "fontSize": "0pt"}},
        {"typography": {**FONT, "fontFamily": "Arial"}},
        {"typography": {**FONT, "fontWeight": "600"}},
        {"typography": {**FONT, "color": "#112233"}},
        {"typography": {**FONT, "textDecoration": "line-through"}},
        {"typography": {**FONT, "transform": "upper"}},
        {"typography": {**FONT, "character_spacing": " "}},
    ],
)
def test_invalid_or_unrepresentable_value_typography_is_refused(change):
    choice = _choice()
    choice["value"].update(change)
    with pytest.raises(ProjectError, match="--design"):
        figure_design.validate(_stage([CARDS[0]]), [choice])


def test_value_and_label_roles_must_be_separate_and_match_recorded_order():
    choice = _choice()
    choice["label"]["box"] = [25, 65, 100, 80]
    with pytest.raises(ProjectError, match="separate"):
        figure_design.validate(_stage([CARDS[0]]), [choice])
    choice = _choice()
    choice["label_position"] = "aboveValue"
    with pytest.raises(ProjectError, match="label_position"):
        figure_design.validate(_stage([CARDS[0]]), [choice])


def test_unobserved_label_is_explicitly_absent():
    choice = _choice()
    choice["label"] = None
    assert figure_design.validate(_stage([CARDS[0]]), [choice])[0]["label"] is None


def test_suggestions_expose_measured_parts_and_leave_visual_decisions_unconfirmed():
    entry = _stage()
    entry["elements"][0]["items"][0]["parts"] = [{"box": [25, 40, 100, 70], "ink": "#112233"}]
    before = deepcopy(entry)
    suggested = figure_design.suggest(entry)

    assert [choice["box"] for choice in suggested["value"]] == CARDS
    assert all(choice["radius"] is None and choice["value"] is None and choice["label_position"] is None for choice in suggested["value"])
    assert suggested["candidates"] == entry["elements"][0]["items"]
    assert suggested["uncertainties"] == ["figure_design"] and entry == before


def test_materialized_figures_take_square_shape_order_alignment_colors_and_fonts_from_reviewed_design():
    canvas, entry = _canvas(), _stage()
    choices = [_choice(), _choice(CARDS[1], above=True)]
    choices[1]["radius"] = 9
    choices[1]["shadow"] = True
    choices[1]["vertical_alignment"] = "top"
    choices[1]["value"]["alignment"] = "right"
    choices[1]["label"]["alignment"] = "right"
    choices[1]["label"]["typography"].update(transform="upper", character_spacing="\u2009", fontStyle="italic", textDecoration="underline")
    entry["design"] = choices
    before, pixels = deepcopy(entry), canvas.tobytes()
    first, second = (item["style"] for item in figure_styles.materialize(entry, canvas))

    assert _props(first, "shapeCustomRectangle") == {"tileShape": "rectangle", "rectangleRoundedCurve": 0}
    assert first["container"]["border"][0]["properties"] == {"show": False, "radius": 0}
    assert first["container"]["dropShadow"][0]["properties"] == {"show": False}
    assert _props(first, "label")["position"] == "belowValue" and _props(first, "label")["matchValueAlignment"] is False
    assert _props(first, "value")["horizontalAlignment"] == _props(first, "label")["horizontalAlignment"] == "left"
    assert _props(first, "value")["fontColor"] == {"solid": "#112233"}
    assert _props(first, "label")["fontColor"] == {"solid": "#0066CC"}
    assert _props(first, "value")["fontSize"] == 18 and _props(first, "value")["bold"] is True
    assert _props(first, "label")["fontSize"] == 11
    assert first["container"]["background"][0]["properties"]["color"] == {"solid": "#FAFAFA"}
    assert _props(first, "outline")["show"] is False
    assert _props(first, "shadowCustom")["show"] is False
    assert _props(first, "spacing")["verticalSpacing"] == 12
    assert _props(first, "padding") == {"paddingUniform": 15, "paddingIndividual": False}
    assert _props(first, "layout")["paddingUniform"] == 0
    assert first["container"]["padding"] == [{"properties": {"left": 0, "top": 0, "right": 0, "bottom": 0}, "selector": {"id": "default"}}]
    assert _props(second, "shapeCustomRectangle")["rectangleRoundedCurve"] == 9
    assert _props(second, "label")["position"] == "aboveValue"
    assert _props(second, "value")["horizontalAlignment"] == "right" and _props(second, "layout")["alignment"] == "top"
    assert _props(second, "label")["italic"] is True and _props(second, "label")["underline"] is True
    assert _props(second, "shadowCustom")["show"] is True
    assert second["label_text"] == {"transform": "upper", "character_spacing": "\u2009"}
    assert entry == before and canvas.tobytes() == pixels


def test_materialization_remeasures_colors_and_does_not_trust_old_element_ink():
    entry = _stage([CARDS[0]])
    entry["elements"][0]["items"][0].update(fill="#FF0000", ink="#FF0000")
    entry["design"] = [_choice()]
    canvas = _canvas()
    first = figure_styles.materialize(entry, canvas)[0]["style"]
    left, top, right, bottom = entry["design"][0]["label"]["box"]
    ImageDraw.Draw(canvas).rectangle((left, top, right - 1, bottom - 1), fill="#773399")
    changed = figure_styles.materialize(entry, canvas)[0]["style"]

    assert first["container"]["background"][0]["properties"]["color"] == {"solid": "#FAFAFA"}
    assert _props(first, "label")["fontColor"] == {"solid": "#0066CC"}
    assert _props(changed, "label")["fontColor"] == {"solid": "#773399"}


def test_staged_card_inset_is_applied_once_and_replaces_inherited_container_padding():
    entry = _stage([CARDS[0]])
    entry["design"] = [_choice()]
    style = figure_styles.materialize(entry, _canvas())[0]["style"]
    inherited = {"padding": [{"properties": {side: 8 for side in ("left", "top", "right", "bottom")}, "selector": {"id": "default"}}]}
    from spotultra.core.report import pbir

    pbir.merge_entries(inherited, "padding", style["container"]["padding"])
    assert len(inherited["padding"]) == 1
    assert inherited["padding"][0]["properties"] == {"left": 0, "top": 0, "right": 0, "bottom": 0}
    assert _props(style, "layout")["paddingUniform"] == 0
    assert _props(style, "padding")["paddingUniform"] == entry["design"][0]["padding"]


def test_staged_panel_fill_and_shadow_override_internal_and_external_defaults():
    entry = _stage()
    entry["design"] = [_choice(), _choice(CARDS[1], above=True)]
    first, second = (item["style"] for item in figure_styles.materialize(entry, _canvas().convert("RGBA")))
    assert _props(first, "layout")["backgroundFillColor"] == {"solid": "#FAFAFA"}
    assert _props(second, "layout")["backgroundFillColor"] == {"solid": "#DDEEFF"}
    assert _props(first, "fillCustom") == {"show": True, "fillColor": {"solid": "#FAFAFA"}, "transparency": 0}
    assert _props(second, "fillCustom")["fillColor"] == {"solid": "#DDEEFF"}
    for style in (first, second):
        layout = _props(style, "layout")
        assert layout["backgroundShow"] is True and layout["backgroundTransparency"] == 0
        assert "backgroundColor" not in layout
        assert _props(style, "shadowCustom")["show"] is False
        assert style["container"]["dropShadow"][0]["properties"]["show"] is False


def test_materialized_absent_label_disables_the_inherited_label():
    entry = _stage([CARDS[0]])
    choice = _choice()
    choice["label"] = None
    entry["design"] = [choice]
    style = figure_styles.materialize(entry, _canvas())[0]["style"]

    assert _props(style, "label")["show"] is False
    assert style["label_text"] == {"transform": "none", "character_spacing": ""}


def _materialized():
    entry = _stage()
    entry["design"] = [_choice(), _choice(CARDS[1], above=True)]
    entry["figure_styles"] = figure_styles.materialize(entry, _canvas())
    entry["figure_styles_source"] = figure_checks.fingerprint(entry)
    return entry


def test_saved_styles_validate_without_reading_pixels_or_recompiling(monkeypatch):
    entry = _materialized()
    before = deepcopy(entry)
    monkeypatch.setattr(figure_styles, "materialize", lambda *args: pytest.fail("compiled figure styles are stage output"))
    monkeypatch.setattr(figure_styles.elements, "look", lambda *args: pytest.fail("saved style validation must not read pixels"))

    assert figure_checks.problems(entry) == [] and entry == before


def test_measured_design_changes_stale_saved_styles_but_timestamps_do_not():
    entry = _materialized()
    entry["rendered_utc"] = "later"
    entry["elements"][0]["rendered_utc"] = "later"
    assert figure_checks.problems(entry) == []
    entry["design"][0]["radius"] = 4
    assert "stale" in " ".join(figure_checks.problems(entry))
    entry = _materialized()
    entry["elements"][0]["items"][0]["fill"] = "#778899"
    assert "stale" in " ".join(figure_checks.problems(entry))


@pytest.mark.parametrize("defect", ["missing", "duplicate", "foreign", "style", "coverage", "label"])
def test_saved_style_coverage_and_structure_are_validated(defect):
    entry = _materialized()
    if defect == "missing":
        entry.pop("figure_styles")
    elif defect == "duplicate":
        entry["figure_styles"].append(deepcopy(entry["figure_styles"][0]))
    elif defect == "foreign":
        entry["figure_styles"][0]["box"] = [0, 0, 100, 100]
    elif defect == "style":
        entry["figure_styles"][0]["style"]["objects"] = []
    elif defect == "coverage":
        entry["figure_styles"].pop()
    else:
        entry["figure_styles"][0]["style"]["label_text"] = {"transform": "upper"}
    assert figure_checks.problems(entry)


def _card_parts():
    entry = _stage([CARDS[0]])
    first = entry["elements"][0]["items"][0]
    first["parts"] = [
        {"box": [25, 40, 60, 70]},
        {"box": [25, 100, 40, 113]},
        {"box": [25, 160, 40, 170]},
        {"box": [42, 160, 65, 170]},
        {"box": [25, 178, 145, 186]},
    ]
    entry["design"] = [_choice()]
    return entry


def test_figure_part_assignment_reports_omitted_evidence_and_keeps_ids_after_reordering():
    entry = _card_parts()
    first = figure_design.coverage(entry)[0]
    assert [record["assignment"] for record in first["parts"]] == ["value", "label", None, None, None]
    note_ids = first["unassigned"][:2]
    track_id = first["unassigned"][-1]
    entry["design"][0]["components"] = [
        {"role": "commentary", "parts": note_ids, "box": [22, 155, 90, 172], "id": "note"},
        {"role": "unsupported", "parts": [track_id], "box": [25, 177, 145, 187], "reason": "animated range marker"},
    ]
    entry["elements"][0]["items"][0]["parts"].reverse()
    result = figure_design.suggest(entry)["coverage"][0]
    assert result["unassigned"] == [] and result["unsupported"] == [track_id]
    assert result["unsupported_components"][0]["reason"] == "animated range marker"
    assert {r["id"] for r in result["parts"] if r["assignment"] == "commentary"} == set(note_ids)
    assert {r["id"] for r in first["parts"]} == {r["id"] for r in result["parts"]}


@pytest.mark.parametrize("change", ["stale", "out_of_bounds", "primary", "duplicate", "foreign", "text", "unknown", "reason"])
def test_visual_evidence_cannot_be_lost_to_invalid_or_duplicate_assignments(change):
    entry = _card_parts()
    note_ids = figure_design.coverage(entry)[0]["unassigned"][:2]
    child = {"role": "commentary", "parts": note_ids, "box": [22, 155, 90, 172]}
    children = [child]
    if change == "stale":
        child["parts"] = ["absent"]
    elif change == "out_of_bounds":
        child["box"] = [0, 0, 90, 180]
    elif change == "primary":
        child["parts"] = [figure_design.coverage(entry)[0]["parts"][0]["id"]]
        child["box"] = CARDS[0]
    elif change == "duplicate":
        children.append({**child, "id": "secondNote"})
    elif change == "foreign":
        child["box"] = [25, 178, 145, 186]
    elif change == "text":
        child["text"] = "Source business commentary"
    elif change == "unknown":
        child["role"] = "something"
    else:
        child["role"] = "unsupported"
    entry["design"][0]["components"] = children
    with pytest.raises(ProjectError):
        figure_design.validate(entry, entry["design"])


def test_materialize_preserves_reviewed_secondary_appearance_and_reports_stale_compiled_geometry():
    entry = _card_parts()
    note_ids = figure_design.coverage(entry)[0]["unassigned"][:2]
    track = figure_design.coverage(entry)[0]["unassigned"][-1]
    canvas = _canvas()
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((22, 155, 89, 171), fill="#FFEEDD")
    draw.rectangle((24, 157, 28, 165), fill="#441122")
    draw.rectangle((25, 178, 144, 185), fill="#DDEEFF")
    draw.rectangle((25, 178, 88, 185), fill="#225577")
    entry["design"][0]["components"] = [
        {"id": "badge", "role": "status", "parts": note_ids, "box": [22, 155, 90, 172], "ink": [24, 157, 28, 165], "radius": 8},
        {"id": "pace", "role": "progress", "parts": [track], "box": [25, 178, 145, 186], "fill": [27, 180, 37, 184], "track": [120, 180, 129, 184]},
        {"id": "stripe", "role": "decoration", "parts": [], "box": [12, 20, 14, 196]},
    ]
    entry["figure_styles"] = figure_styles.materialize(entry, canvas)
    entry["figure_styles_source"] = figure_checks.fingerprint(entry)
    assert figure_checks.problems(entry) == []
    style = entry["figure_styles"][0]["style"]
    assert style["value_box"] == entry["design"][0]["value"]["box"]
    assert style["label_box"] == entry["design"][0]["label"]["box"]
    badge, pace, stripe = style["components"]
    assert badge["fill"] == "#FFEEDD" and badge["text"]["fontColor"]["solid"] == "#441122" and badge["radius"] == 8
    assert pace["fill"] == "#225577" and pace["track"] == "#DDEEFF"
    assert stripe["role"] == "decoration" and stripe["box"] == [12, 20, 14, 196]
    pace["box"] = [25, 178, 65, 186]
    assert "reviewed roles and geometry" in " ".join(figure_checks.problems(entry))
