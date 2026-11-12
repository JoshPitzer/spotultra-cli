from copy import deepcopy

import pytest
from PIL import Image, ImageDraw

from spotultra.commands.design.example.headers import checks as header_checks
from spotultra.commands.design.example.headers import design as header_design
from spotultra.commands.design.example.headers import styles as header_styles
from spotultra.errors import ProjectError

TITLE = [10, 10, 190, 40]
GROUP = [210, 20, 390, 100]
FONT = {"fontFamily": "Arial, sans-serif", "fontSize": "11pt", "fontWeight": "bold", "transform": "none", "character_spacing": ""}


def _text(identity, box, content, **typography):
    return {"id": identity, "kind": "text", "box": box, "alignment": "center", "typography": {**FONT, **typography}, "content": content}


def _choice():
    return {
        "box": list(GROUP),
        "surface": {"background": [211, 85, 389, 99], "border": None, "radius": 4},
        "items": [
            {"id": "mark", "kind": "image", "box": [220, 30, 245, 55], "logo": False},
            _text("caption", [250, 30, 375, 50], {"text": "Published {reference}"}),
            _text("updated", [250, 60, 375, 80], {"intent": "latest publication time", "binding": None, "preview": "Sample publication time"}),
        ],
    }


def _entry():
    return {
        "status": "captured",
        "elements": [{"region": [0, 0, 400, 120], "items": [{"box": list(TITLE), "fill": "#4433BB"}, {"box": list(GROUP), "fill": "#4433BB"}]}],
        "names": {"title": list(TITLE), "subtitle": None},
    }


def _layer():
    layer = Image.new("RGBA", (400, 120), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for box in (TITLE, GROUP):
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="#4433BB")
    for box in ([250, 30, 375, 50], [250, 60, 375, 80]):
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="#FAFBFC")
    draw.ellipse((222, 32, 242, 52), outline="#FCFDFE", width=2)
    draw.line((232, 35, 232, 43, 237, 43), fill="#FCFDFE", width=2)
    return layer


def _compiled():
    entry = _entry()
    entry["design"] = [_choice()]
    entry["header_visuals"] = header_styles.materialize(entry, _layer())
    entry["header_visuals_source"] = header_checks.fingerprint(entry)
    return entry


def test_only_unnamed_header_content_needs_complete_interpretation():
    entry = _entry()
    before = deepcopy(entry)
    assert header_design.remaining(entry) == [entry["elements"][0]["items"][1]]
    proposal = header_design.suggest(entry)
    assert proposal["value"] == [{"box": GROUP, "surface": {"background": None, "border": None, "radius": 0}, "items": []}]
    assert proposal["uncertainties"] == ["header_design"]
    with pytest.raises(ProjectError, match="every element"):
        header_design.validate(entry, None)
    with pytest.raises(ProjectError, match="every current header element"):
        header_design.validate(entry, [])
    assert entry == before


def test_named_title_and_subtitle_do_not_require_empty_design_records():
    entry = _entry()
    entry["names"]["subtitle"] = GROUP
    assert header_design.remaining(entry) == []
    assert header_design.validate(entry, None) == []
    assert header_design.validate(entry, []) == []
    assert header_styles.materialize(entry, _layer()) == []
    assert header_styles.assets(entry, _layer(), Image.new("RGBA", (4, 4))) == {}
    assert header_checks.problems(entry) == []
    assert header_design.suggest(entry)["uncertainties"] == []


def test_overlapping_region_measurements_are_deduplicated():
    entry = _entry()
    entry["elements"].append({"region": [200, 0, 400, 120], "items": [{"box": list(GROUP), "fill": "#4433BB"}]})
    result = header_design.validate(entry, [_choice()])
    assert len(result) == 1 and result[0]["box"] == GROUP


def test_normalized_choices_are_independent_of_the_input():
    choice = _choice()
    accepted = header_design.validate(_entry(), [choice])
    assert accepted[0]["items"][1]["typography"]["fontStyle"] == "normal"
    accepted[0]["items"][0]["box"][0] = 1
    accepted[0]["items"][1]["content"]["text"] = "Different"
    assert choice["items"][0]["box"][0] == 220
    assert choice["items"][1]["content"]["text"] == "Published {reference}"


@pytest.mark.parametrize("given", [None, {}, [], [_choice(), _choice()], [{"box": TITLE, "surface": _choice()["surface"], "items": _choice()["items"]}]])
def test_missing_duplicate_or_named_group_coverage_is_refused(given):
    with pytest.raises(ProjectError, match="--design"):
        header_design.validate(_entry(), given)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("background", [200, 20, 220, 30]),
        ("border", [210, 20, 210, 30]),
        ("radius", -1),
        ("radius", True),
        ("radius", 41),
    ],
)
def test_invalid_surface_geometry_is_refused(key, value):
    choice = _choice()
    choice["surface"][key] = value
    with pytest.raises(ProjectError, match="--design"):
        header_design.validate(_entry(), [choice])


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("id", "2invalid"),
        ("id", "caption"),
        ("id", "CAPTION"),
        ("kind", "button"),
        ("box", None),
        ("box", [205, 60, 375, 80]),
        ("alignment", "justify"),
        ("typography", {}),
        ("content", {}),
        ("content", {"text": ""}),
        ("content", {"intent": "", "binding": None, "preview": "Sample"}),
        ("content", {"intent": "publication", "binding": {}, "preview": "Sample"}),
        ("content", {"intent": "publication", "binding": None, "preview": ""}),
        ("content", {"text": "Literal", "binding": None}),
    ],
)
def test_invalid_or_ambiguous_children_are_refused(key, value):
    choice = _choice()
    choice["items"][2][key] = value
    with pytest.raises(ProjectError, match="--design"):
        header_design.validate(_entry(), [choice])


@pytest.mark.parametrize("change", [{"color": "#FFFFFF"}, {"fontFamily": "Arial"}, {"fontWeight": "900"}, {"transform": "upper"}, {"character_spacing": " "}])
def test_dynamic_content_requires_supported_complete_native_typography(change):
    choice = _choice()
    choice["items"][2]["typography"].update(change)
    with pytest.raises(ProjectError, match="--design"):
        header_design.validate(_entry(), [choice])


def test_dynamic_content_can_record_known_measure_binding_without_changing_the_literal_caption():
    choice = _choice()
    choice["items"][2]["content"]["binding"] = "Latest publication"
    choice["items"][1]["typography"].update(transform="upper", character_spacing=" ")
    compiled = header_styles.materialize({**_entry(), "design": [choice]}, _layer())[0]
    assert compiled["items"][1]["content"] == {"text": "Published {reference}"}
    assert compiled["items"][1]["style"]["transform"] == "upper"
    assert compiled["items"][2]["content"]["binding"] == "Latest publication"


def test_materialization_saves_surface_text_and_artwork_without_reading_or_writing_files():
    entry, layer = _entry(), _layer()
    entry["design"] = [_choice()]
    before, pixels = deepcopy(entry), layer.tobytes()
    group = header_styles.materialize(entry, layer)[0]
    assert set(group) == {"box", "surface", "items"}
    assert group["box"] == GROUP
    surface = group["surface"]
    assert surface["objects"]["fill"][0]["properties"]["show"] is True
    assert surface["objects"]["fill"][1]["properties"]["fillColor"] == {"solid": "#4433BB"}
    assert surface["objects"]["outline"][0]["properties"]["show"] is False
    assert surface["objects"]["shape"][0]["properties"] == {"tileShape": "rectangleRoundedByPixel", "rectangleRoundedCurve": 4}
    assert surface["container"]["dropShadow"] == [{"properties": {"show": False}}]
    assert group["items"][0] == {"id": "mark", "kind": "image", "box": [220, 30, 245, 55], "asset": "header-mark.png"}
    assert group["items"][1]["style"]["color"] == "#FAFBFC"
    assert group["items"][1]["style"]["alignment"] == "center"
    assert group["items"][2]["content"] == {"intent": "latest publication time", "binding": None, "preview": "Sample publication time"}
    default = Image.new("RGBA", (40, 10), "#1B8CF5")
    images = header_styles.assets(entry, layer, default)
    assert set(images) == {"header-mark.png"}
    assert images["header-mark.png"].size == (25, 25)
    assert images["header-mark.png"].tobytes() == layer.crop((220, 30, 245, 55)).tobytes()
    branded = deepcopy(entry)
    branded["design"][0]["items"][0]["logo"] = True
    shown = header_styles.assets(branded, layer, default)["header-mark.png"]
    assert shown.size == (40, 10) and shown is not default and shown.tobytes() == default.tobytes()
    unstated = deepcopy(entry)
    del unstated["design"][0]["items"][0]["logo"]
    with pytest.raises(ProjectError, match="states exactly"):
        header_design.validate(unstated, unstated["design"])
    branded["design"][0]["items"][0]["logo"] = "yes"
    with pytest.raises(ProjectError, match="logo true for a company or product logo"):
        header_design.validate(branded, branded["design"])
    assert header_styles.asset_names({**entry, "header_visuals": [group]}) == ["header-mark.png"]
    assert entry == before and layer.tobytes() == pixels


def test_transparent_surfaces_and_square_corners_are_explicit():
    choice = _choice()
    choice["surface"].update(background=None, radius=0, border=[210, 20, 390, 21])
    entry = {**_entry(), "design": [choice]}
    surface = header_styles.materialize(entry, _layer())[0]["surface"]
    assert surface["objects"]["fill"][0]["properties"]["show"] is False
    assert surface["objects"]["shape"][0]["properties"]["tileShape"] == "rectangle"
    assert surface["objects"]["outline"][0]["properties"]["show"] is True


def test_samples_must_remain_inside_the_published_opaque_source_layer():
    entry = {**_entry(), "design": [_choice()]}
    cropped = _layer().crop((0, 0, 380, 120))
    with pytest.raises(ProjectError, match="outside the layer canvas"):
        header_styles.materialize(entry, cropped)
    transparent = _layer()
    transparent.putpixel((221, 31), (0, 0, 0, 0))
    with pytest.raises(ProjectError, match="transparent layer area"):
        header_styles.assets(entry, transparent, Image.new("RGBA", (4, 4)))
    with pytest.raises(ProjectError, match="transparent layer area"):
        header_styles.materialize(entry, transparent)


def test_saved_styles_validate_without_recompiling_or_remeasuring(monkeypatch):
    entry = _compiled()
    before = deepcopy(entry)
    monkeypatch.setattr(header_styles, "materialize", lambda *args: pytest.fail("promotion must consume saved header visuals"))
    monkeypatch.setattr(header_styles.elements, "look", lambda *args: pytest.fail("validation must not measure image pixels"))
    assert header_checks.problems(entry) == []
    assert entry == before


@pytest.mark.parametrize("defect", ["design", "fingerprint", "missing", "box", "children", "kind", "asset", "content", "typography", "surface"])
def test_missing_stale_or_corrupt_saved_interpretations_are_reported(defect):
    entry = _compiled()
    group = entry["header_visuals"][0]
    if defect == "design":
        entry.pop("design")
    elif defect == "fingerprint":
        entry["header_visuals_source"] = "stale"
    elif defect == "missing":
        entry.pop("header_visuals")
    elif defect == "box":
        group["box"][0] += 1
    elif defect == "children":
        group["items"].pop()
    elif defect == "kind":
        group["items"][0]["kind"] = "text"
    elif defect == "asset":
        group["items"][0]["asset"] = "somewhere-else.png"
    elif defect == "content":
        group["items"][2]["content"]["binding"] = "Invented binding"
    elif defect == "typography":
        group["items"][1]["style"]["fontSize"] = "24pt"
    else:
        group["surface"]["objects"] = []
    assert header_checks.problems(entry)


def test_named_role_changes_invalidate_saved_header_visuals():
    entry = _compiled()
    entry["names"]["title"] = None
    assert header_checks.problems(entry)
    assert header_checks.fingerprint(entry) != entry["header_visuals_source"]


def test_absent_layer_has_no_saved_design_requirement():
    assert header_checks.problems({"status": "absent"}) == []
    with pytest.raises(ProjectError, match="captured header"):
        header_design.validate({"status": "absent"}, [])


@pytest.mark.parametrize("defect", ["objects", "fill", "shape", "shadow", "colour"])
def test_saved_surface_cannot_lose_or_invent_its_source_treatment(defect):
    entry = _compiled()
    surface = entry["header_visuals"][0]["surface"]
    if defect == "objects":
        surface["objects"] = {}
    elif defect == "fill":
        surface["objects"]["fill"][0]["properties"]["show"] = False
    elif defect == "shape":
        surface["objects"]["shape"][0]["properties"]["rectangleRoundedCurve"] = 40
    elif defect == "shadow":
        surface["container"]["dropShadow"][0]["properties"]["show"] = True
    else:
        surface["objects"]["fill"][1]["properties"].pop("fillColor")
    assert header_checks.problems(entry)
