import json

import pytest
from pbip_test_support import published_tree
from visual_test_support import template_rules

from spotultra.core import settings
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import writer
from spotultra.errors import SpecError


def _navigation(x, y, width, height, *, label=True, icon=False, asset=False):
    style = {"fontFamily": "Arial, sans-serif", "fontSize": "14pt", "fontWeight": "bold", "transform": "upper", "character_spacing": ""}
    definition = {
        "label": {"box": [x + 20, y + 10, x + width - 20, y + height - 10], "alignment": "center", "typography": style} if label else None,
        "icon": {"name": "rightArrow", "box": [x + 2, y + 5, x + 14, y + 17]} if icon else None,
        "states": {
            "normal": {"fill": None, "ink": "#17283A", "outline": None, "radius": 0},
            "selected": {"fill": "#DDEEFF", "ink": "#234567", "outline": None, "radius": 9},
        },
    }
    if asset:
        definition["selected_asset"] = "selection.png"
    return {"role": "navigation", "x": x, "y": y, "width": width, "height": height, "navigation": definition}


def _emit(project_dir, tmp_path, entries, names):
    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
    (folder / catalog_layout.ASSETS_DIR / "selection.png").write_bytes(b"selected-surface")
    settings.set_values(folder, {"layout": {"slots": entries}})
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    result = writer.write(
        {"name": "Preview", "pages": [{"name": name} for name in names]},
        model,
        tmp_path,
        settings.report_template_in(folder),
        "powerbi://example/Test",
    )
    path = published_tree(result["folder"], tmp_path)
    pages = [
        sorted((json.loads(file.read_text()) for file in pg.glob("visuals/*/visual.json")), key=lambda v: v["position"]["tabOrder"])
        for pg in sorted((path / "definition/pages").iterdir())
        if pg.is_dir()
    ]
    return path, pages


def _value(properties, key):
    return properties[key]["expr"]["Literal"]["Value"]


def test_interactive_rail_uses_item_bounds_and_moves_active_surface_with_navigation(project_dir, tmp_path):
    entries = [_navigation(30, y, 180, 50, asset=True) for y in (40, 110)]
    path, pages = _emit(project_dir, tmp_path, entries, ["Overview", "Financial Operations and Performance"])
    assert (path / "StaticResources/RegisteredResources/selection.png").read_bytes() == b"selected-surface"
    for page_index, visuals in enumerate(pages):
        actions = [v for v in visuals if v["visual"]["visualType"] == "actionButton"]
        images = [v for v in visuals if v["visual"]["visualType"] == "image"]
        assert len(actions) == 2 and len(images) == 1
        assert images[0]["position"]["y"] == actions[page_index]["position"]["y"]
        assert images[0]["position"]["z"] < actions[page_index]["position"]["z"]
        image = images[0]["visual"]
        props = image["objects"]["image"][0]["properties"]
        assert _value(props, "fit") == "'Stretch'"
        assert props["sourceFile"]["image"]["url"]["expr"]["ResourcePackageItem"]["ItemName"] == "selection.png"
        padding = image["visualContainerObjects"]["padding"]
        assert (
            len(padding) == 1
            and "selector" not in padding[0]
            and all(_value(padding[0]["properties"], side) == "0D" for side in ("top", "bottom", "left", "right"))
        )

        for index, action in enumerate(actions):
            assert action["position"]["width"] == 180 and action["position"]["height"] == 50
            native = action["visual"]
            link = native["visualContainerObjects"]["visualLink"][0]["properties"]
            assert _value(link, "type") == "'PageNavigation'"
            assert _value(link, "navigationSection").startswith(f"'p0{index + 1}_")
            assert _value(native["objects"]["outline"][0]["properties"], "show") == "false"
            assert _value(native["objects"]["fill"][0]["properties"], "show") == "false"
            text = next(e["properties"] for e in native["objects"]["text"] if e.get("selector") == {"id": "default"})
            assert _value(text, "text") == ("'OVERVIEW'" if index == 0 else "'FINANCIAL OPERATIONS AND PERFORMANCE'")
            assert _value(text, "horizontalAlignment") == "'center'"
            assert _value(text["fontColor"]["solid"], "color") == ("'#234567'" if index == page_index else "'#17283A'")
            assert _value(text, "fontFamily") == "'Arial, sans-serif'"
            size = float(_value(text, "fontSize").rstrip("D"))
            assert size == 14 if index == 0 else 0 < size < 14


def test_single_styled_navigation_slot_names_every_missing_page_once(project_dir, tmp_path):
    entry = _navigation(30, 40, 160, 45)
    with pytest.raises(SpecError) as failed:
        _emit(project_dir, tmp_path, [entry], ["Overview", "Sales", "Exceptions"])
    message = str(failed.value)
    assert message.count("1 of 3 required navigation buttons") == 1
    assert "cannot reach 'Sales', 'Exceptions'" in message


def test_reviewed_single_icon_item_is_a_full_size_page_action(project_dir, tmp_path):
    entry = _navigation(30, 40, 80, 45, label=False, icon=True)
    _, pages = _emit(project_dir, tmp_path, [entry], ["Summary"])
    button = pages[0][0]["visual"]
    assert button["visualType"] == "actionButton"
    assert _value(button["objects"]["text"][0]["properties"], "show") == "false"
    assert _value(button["objects"]["icon"][1]["properties"], "shapeType") == "'rightArrow'"
    assert _value(button["objects"]["shape"][0]["properties"], "rectangleRoundedCurve") == "9L"
    assert _value(button["visualContainerObjects"]["visualLink"][0]["properties"], "tooltip") == "'Summary'"


@pytest.mark.parametrize("change,match", [("box", "inside"), ("font", "fontSize"), ("asset", "not in the template"), ("outline", "hex colour")])
def test_malformed_navigation_refused_before_template_write(catalog_root, change, match):
    entry = _navigation(30, 40, 180, 50)
    nav = entry["navigation"]
    if change == "box":
        nav["label"]["box"][0] = 0
    elif change == "font":
        nav["label"]["typography"]["fontSize"] = "tiny"
    elif change == "asset":
        nav["selected_asset"] = "missing.png"
    else:
        nav["states"]["selected"]["outline"] = ""
    folder = catalog_records.report_template_dir(catalog_root)
    before = (folder / "layout.yaml").read_bytes()
    with pytest.raises(SpecError, match=match):
        settings.set_values(folder, {"layout": {"slots": [entry]}})
    assert (folder / "layout.yaml").read_bytes() == before
