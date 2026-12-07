import copy
import json

import pytest
from pbip_test_support import published_tree
from visual_test_support import template_rules

from spotultra.core import settings
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import slots, writer
from spotultra.errors import SpecError


def _slot(index, chosen):
    return {"role": "slicer", "x": 24, "y": 80 + 130 * index, "width": 500, "height": 110, "slicer": chosen}


def _plain(colour):
    return {
        "mode": "dropdown",
        "objects": {key: [{"properties": {"background": {"solid": colour}}}] for key in ("header", "items")},
        "container": {"background": [{"properties": {"show": True, "color": {"solid": colour}, "transparency": 0}}]},
    }


def _tiles(rows, columns, gap, colour):
    return {
        "mode": "tiles",
        "objects": {
            "layout": [{"properties": {"rowCount": rows, "columnCount": columns, "cellPadding": gap}}],
            "fillCustom": [{"properties": {"fillColor": {"solid": colour}}, "selector": {"id": "selected"}}],
        },
    }


def _build(project_dir, report_dir, tmp_path, chosen, content=None, pages=1):
    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
    settings.set_values(folder, {"layout": {"slots": [_slot(i, item) for i, item in enumerate(chosen)]}})
    template = settings.report_template_in(folder)
    before = copy.deepcopy(template)
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = {
        "name": "Shop Report",
        "pages": [{"name": f"Page {i + 1}", "slicers": content or ["Customer[Segment]"] * len(chosen)} for i in range(pages)],
    }
    built = writer.write(spec, model, tmp_path / "out", template, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")
    assert template == before
    found = []
    for page in sorted(published_tree(built["folder"], tmp_path).glob("definition/pages/*")):
        if not page.is_dir():
            continue
        visuals = [json.loads(path.read_text()) for path in page.glob("visuals/*/visual.json")]
        found.append([item["visual"] for item in sorted(visuals, key=lambda item: item["position"]["y"])])
    return found


def _value(visual, where, object_name, property_name):
    return visual[where][object_name][0]["properties"][property_name]["expr"]["Literal"]["Value"]


def test_each_slicer_keeps_its_own_background_across_pages(project_dir, report_dir, tmp_path):
    colours = ("#E1EAF1", "#F1E5D2")
    pages = _build(project_dir, report_dir, tmp_path, [_plain(colour) for colour in colours], pages=2)

    for visuals in pages:
        assert [visual["visualType"] for visual in visuals] == ["slicer", "slicer"]
        assert [visual["objects"]["header"][0]["properties"]["background"]["solid"]["color"]["expr"]["Literal"]["Value"] for visual in visuals] == [
            f"'{colour}'" for colour in colours
        ]
        assert [
            visual["visualContainerObjects"]["background"][0]["properties"]["color"]["solid"]["color"]["expr"]["Literal"]["Value"] for visual in visuals
        ] == [f"'{colour}'" for colour in colours]
        assert all(_value(visual, "objects", "header", "text") == "'Segment'" for visual in visuals)


def test_tile_slots_keep_distinct_multirow_layouts_and_merge_selected_style(project_dir, report_dir, tmp_path):
    layouts = ((2, 3, 6, "#3C6C91"), (3, 2, 12, "#795530"))
    visuals = _build(project_dir, report_dir, tmp_path, [_tiles(*layout) for layout in layouts])[0]

    for visual, (rows, columns, gap, colour) in zip(visuals, layouts, strict=True):
        assert visual["visualType"] == "advancedSlicerVisual"
        assert {key: _value(visual, "objects", "layout", key) for key in ("rowCount", "columnCount", "cellPadding")} == {
            "rowCount": f"{rows}D",
            "columnCount": f"{columns}D",
            "cellPadding": f"{gap}D",
        }
        states = visual["objects"]["fillCustom"]
        assert [state["selector"]["id"] for state in states] == ["default", "selected"]
        selected = states[1]["properties"]
        assert selected["fillColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == f"'{colour}'"
        assert selected["show"]["expr"]["Literal"]["Value"] == "true"
        assert selected["transparency"]["expr"]["Literal"]["Value"] == "0D"


def test_explicit_report_mode_overrides_slot_mode_without_leaking_tile_objects(project_dir, report_dir, tmp_path):
    visuals = _build(project_dir, report_dir, tmp_path, [_tiles(2, 3, 6, "#3C6C91")], ['Customer[Segment] dropdown "Client choice"'])[0]
    visual = visuals[0]

    assert visual["visualType"] == "slicer"
    assert _value(visual, "objects", "data", "mode") == "'Dropdown'"
    assert _value(visual, "objects", "header", "text") == "'Client choice'"
    assert not ({"layout", "fillCustom"} & visual["objects"].keys())


def test_generic_slot_formatting_applies_to_an_explicit_mode_and_fills_theme_values(project_dir, report_dir, tmp_path):
    chosen = {
        "container": {
            "background": [{"properties": {"show": True, "color": {"solid": "{{colors.accent}}"}}}],
            "border": [{"properties": {"show": False, "radius": 7}}],
        }
    }
    visual = _build(project_dir, report_dir, tmp_path, [chosen], ["Customer[Segment] list"])[0][0]
    colour = settings.report_template(catalog_roots.catalog_root())["theme"]["colors"]["accent"]

    assert _value(visual, "objects", "data", "mode") == "'Dropdown'" and _value(visual, "objects", "selection", "singleSelect") == "false"
    assert visual["visualContainerObjects"]["background"][0]["properties"]["color"]["solid"]["color"]["expr"]["Literal"]["Value"] == f"'{colour}'"
    assert _value(visual, "visualContainerObjects", "border", "show") == "true"
    assert _value(visual, "visualContainerObjects", "border", "width") == "0D"


@pytest.mark.parametrize(
    ("chosen", "message"),
    [
        ({"mode": "unknown"}, "slicer.mode"),
        ({"mode": True}, "slicer.mode"),
        ({"unexpected": 1}, "slicer.unexpected"),
        ({"objects": []}, "slicer.objects"),
        ({"objects": {"layout": [{"properties": {"rowCount": 0}}]}}, "rowCount"),
        ({"objects": {"layout": [{"properties": {"columnCount": True}}]}}, "columnCount"),
        ({"objects": {"layout": [{"properties": {"cellPadding": -1}}]}}, "cellPadding"),
        ({"objects": {"layout": [{}]}}, "properties"),
        ({"objects": {"value": [{"properties": {}, "selector": []}]}}, "selector"),
        ({"container": {"background": [{"properties": {"color": {"solid": "{{colors.missing}}"}}}]}}, "names no theme value"),
    ],
)
def test_invalid_slot_slicer_settings_are_refused_without_writes(catalog_root, chosen, message):
    folder = catalog_records.report_template_dir(catalog_root)
    before = {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}

    with pytest.raises(SpecError, match=message):
        settings.set_values(folder, {"layout": {"slots": [_slot(0, chosen)]}})

    assert {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()} == before


def test_slicer_settings_belong_to_slicer_slots(catalog_root):
    folder = catalog_records.report_template_dir(catalog_root)
    wrong = {**_slot(0, {"mode": "tiles"}), "role": "figure"}

    with pytest.raises(SpecError, match="belongs only to a slicer slot"):
        settings.set_values(folder, {"layout": {"slots": [wrong]}})


def test_slot_reader_preserves_per_slot_settings():
    chosen = _tiles(2, 3, 5, "#3C6C91")

    assert slots.read([_slot(0, chosen)])[0].slicer == chosen


def test_a_range_slot_given_a_text_column_yields_to_the_usual_mode_and_only_a_stated_mode_is_refused(project_dir, report_dir, tmp_path):
    colour = "#E1EAF1"
    visual = _build(project_dir, report_dir, tmp_path, [{**_plain(colour), "mode": "between"}], ["Customer[Segment]"])[0][0]

    assert _value(visual, "objects", "data", "mode") == "'Dropdown'"
    assert colour not in json.dumps(visual)
    with pytest.raises(SpecError, match="needs a date or numeric column"):
        _build(project_dir, report_dir, tmp_path / "stated", [{"mode": "dropdown"}], ["Customer[Segment] between"])


@pytest.mark.parametrize("field", ["Order[Shipped]", "Order[Id]"])
def test_range_mode_keeps_compatible_date_and_numeric_fields(project_dir, report_dir, tmp_path, field):
    visual = _build(project_dir, report_dir, tmp_path, [{"mode": "between"}], [field])[0][0]

    assert _value(visual, "objects", "data", "mode") == "'Between'"


def test_a_slot_reviewed_for_one_field_type_styles_that_type_and_yields_to_any_other(project_dir, report_dir, tmp_path):
    colour = "#E1EAF1"
    reviewed = {**_plain(colour), "field_type": "date"}
    other = _build(project_dir, report_dir, tmp_path, [reviewed], ["Customer[Segment]"])[0][0]
    same = _build(project_dir, report_dir, tmp_path / "same", [reviewed], ["Order[Shipped]"])[0][0]

    assert _value(other, "objects", "data", "mode") == "'Dropdown'" and colour not in json.dumps(other)
    assert _value(same, "objects", "data", "mode") == "'Dropdown'" and colour in json.dumps(same)


def test_a_relative_date_slot_given_a_numeric_column_yields_to_the_usual_mode_and_only_a_stated_mode_is_refused(project_dir, report_dir, tmp_path):
    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
    settings.set_values(folder, {"rules": {"slicers": {"modes": {"recent": "Relative"}}}})

    visual = _build(project_dir, report_dir, tmp_path, [{"mode": "recent"}], ["Order[Id]"])[0][0]

    assert _value(visual, "objects", "data", "mode") == "'Dropdown'"
    with pytest.raises(SpecError, match="needs a date column"):
        _build(project_dir, report_dir, tmp_path / "stated", [{"mode": "dropdown"}], ["Order[Id] recent"])


def test_separate_header_value_and_surface_styles_survive_emission(project_dir, report_dir, tmp_path):
    style = {
        "mode": "dropdown",
        "field_type": "text",
        "objects": {
            "header": [{"properties": {"fontColor": {"solid": "#151617"}, "background": {"solid": "#F1F5FE"}, "bold": True}}],
            "items": [{"properties": {"fontColor": {"solid": "#343536"}, "background": {"solid": "#FFFFFF"}, "bold": False}}],
        },
        "container": {
            "background": [{"properties": {"show": False}}],
            "border": [{"properties": {"show": False, "radius": 0}}],
            "dropShadow": [{"properties": {"show": False}}],
        },
    }
    visual = _build(project_dir, report_dir, tmp_path, [style])[0][0]

    for group, colour in (("header", "#151617"), ("items", "#343536")):
        assert visual["objects"][group][0]["properties"]["fontColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == f"'{colour}'"
    assert _value(visual, "visualContainerObjects", "background", "show") == "false"
    assert _value(visual, "visualContainerObjects", "border", "radius") == "0D"
    assert _value(visual, "visualContainerObjects", "dropShadow", "show") == "false"
