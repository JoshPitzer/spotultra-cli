import copy
import json
import shutil
import subprocess

import pytest
from pbip_test_support import published_tree
from text_test_support import ENCODING
from visual_test_support import template_rules

from spotultra.core import settings
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import slots, writer
from spotultra.errors import SpecError


def _style(radius=0, position="belowValue", alignment="left", colour="#4678A1"):
    selector = {"id": "default"}
    return {
        "objects": {
            "value": [{"selector": selector, "properties": {"fontSize": 20, "fontColor": {"solid": "#1C2D3E"}, "horizontalAlignment": alignment}}],
            "label": [
                {
                    "selector": selector,
                    "properties": {
                        "fontSize": 11,
                        "fontColor": {"solid": colour},
                        "position": position,
                        "horizontalAlignment": alignment,
                        "matchValueAlignment": False,
                    },
                }
            ],
            "shapeCustomRectangle": [
                {"selector": selector, "properties": {"tileShape": "rectangle" if radius == 0 else "rectangleRoundedByPixel", "rectangleRoundedCurve": radius}}
            ],
            "spacing": [{"selector": selector, "properties": {"verticalSpacing": 12}}],
        },
        "container": {
            "background": [{"properties": {"show": True, "color": {"solid": "#FEFFFF"}, "transparency": 0}}],
            "border": [{"properties": {"show": False, "radius": radius}}],
            "dropShadow": [{"properties": {"show": False}}],
        },
        "label_text": {"transform": "none", "character_spacing": ""},
    }


def _slot(index, style, width=500):
    return {"role": "figure", "x": 24, "y": 80 + index * 220, "width": width, "height": 200, "figure": style}


def _build(project_dir, report_dir, tmp_path, chosen, content=None, pages=1, width=500):
    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
    settings.set_values(folder, {"layout": {"slots": [_slot(index, style, width) for index, style in enumerate(chosen)]}})
    template = settings.report_template_in(folder)
    before = copy.deepcopy(template)
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = {"name": "Shop Report", "pages": [{"name": f"Page {index + 1}", "figures": content or ["Revenue"] * len(chosen)} for index in range(pages)]}
    built = writer.write(spec, model, tmp_path / "out", template, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")
    assert template == before
    found = []
    for page in sorted(published_tree(built["folder"], tmp_path).glob("definition/pages/*")):
        if page.is_dir():
            visuals = [json.loads(path.read_text(encoding=ENCODING)) for path in page.glob("visuals/*/visual.json")]
            found.append([item["visual"] for item in sorted(visuals, key=lambda item: item["position"]["y"])])
    return built, found


def _properties(visual, section, object_name):
    entries = visual[section][object_name]
    return next((entry["properties"] for entry in entries if entry.get("selector") == {"id": "default"}), entries[0]["properties"])


def _literal(properties, name):
    return properties[name]["expr"]["Literal"]["Value"]


def test_each_figure_preserves_its_shape_order_alignment_and_colours_across_pages(project_dir, report_dir, tmp_path):
    styles = [_style(), _style(14, "aboveValue", "center", "#A15B46")]
    _, pages = _build(project_dir, report_dir, tmp_path, styles, ["Revenue", "Orders"], pages=2)

    for figures in pages:
        assert [figure["visualType"] for figure in figures] == ["cardVisual", "cardVisual"]
        for figure, radius, position, alignment, colour in zip(
            figures, (0, 14), ("belowValue", "aboveValue"), ("left", "center"), ("#4678A1", "#A15B46"), strict=True
        ):
            value = _properties(figure, "objects", "value")
            label = _properties(figure, "objects", "label")
            shape = _properties(figure, "objects", "shapeCustomRectangle")
            border = _properties(figure, "visualContainerObjects", "border")
            assert _literal(value, "horizontalAlignment") == f"'{alignment}'"
            assert _literal(label, "horizontalAlignment") == f"'{alignment}'"
            assert _literal(label, "position") == f"'{position}'" and _literal(label, "matchValueAlignment") == "false"
            assert label["fontColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == f"'{colour}'"
            assert _literal(shape, "rectangleRoundedCurve") == _literal(border, "radius") == f"{radius}D"
            assert _literal(shape, "tileShape") == ("'rectangle'" if radius == 0 else "'rectangleRoundedByPixel'")
            assert _literal(border, "show") == ("true" if radius else "false")
            if radius:
                assert _literal(border, "width") == "0D"
                assert border["color"] == _properties(figure, "visualContainerObjects", "background")["color"]
            assert _literal(_properties(figure, "visualContainerObjects", "dropShadow"), "show") == "false"
            assert len(figure["objects"]["value"]) == len(figure["objects"]["label"]) == 1


def test_figure_keeps_live_binding_and_transforms_its_new_report_caption(project_dir, report_dir, tmp_path):
    style = _style()
    style["label_text"] = {"transform": "upper", "character_spacing": "\u2009"}
    _, pages = _build(project_dir, report_dir, tmp_path, [style], [{"Orders": "New count"}])
    projection = pages[0][0]["query"]["queryState"]["Data"]["projections"][0]

    assert projection["field"]["Measure"]["Property"] == "Orders (card)"
    assert projection["displayName"] == "N\u2009E\u2009W C\u2009O\u2009U\u2009N\u2009T"


def test_staged_label_font_size_controls_the_label_fit_check(project_dir, report_dir, tmp_path):
    style = _style()
    style["objects"]["label"][0]["properties"]["fontSize"] = 40
    with pytest.raises(SpecError, match=r"the label is .* and the card fits"):
        _build(project_dir, report_dir, tmp_path, [style], [{"Orders": "A wider caption"}], width=200)


def test_staged_value_font_size_controls_display_units(project_dir, report_dir, tmp_path):
    style = _style()
    style["objects"]["value"][0]["properties"]["fontSize"] = 100
    _, pages = _build(project_dir, report_dir, tmp_path, [style], ["Orders"], width=200)
    units = _literal(_properties(pages[0][0], "objects", "value"), "labelDisplayUnits")

    assert units != "'0'"


def test_an_explicitly_hidden_figure_label_does_not_require_caption_room(project_dir, report_dir, tmp_path):
    style = _style()
    style["objects"]["label"][0]["properties"].update(show=False, fontSize=40)
    _, pages = _build(project_dir, report_dir, tmp_path, [style], [{"Orders": "A deliberately longer hidden caption"}], width=200)

    assert _literal(_properties(pages[0][0], "objects", "label"), "show") == "false"


@pytest.mark.parametrize("extra", [{"with": ["Revenue"]}, {"trend": "Order[Shipped]"}])
def test_staged_figure_refuses_content_without_reviewed_reference_or_trend_areas(project_dir, report_dir, tmp_path, extra):
    with pytest.raises(SpecError, match="staged figure design"):
        _build(project_dir, report_dir, tmp_path, [_style()], [{"Orders": "Count", **extra}])


def test_figure_theme_slots_are_resolved_without_changing_other_cards(project_dir, report_dir, tmp_path):
    style = _style()
    style["objects"]["label"][0]["properties"]["fontColor"] = {"solid": "{{colors.accent}}"}
    _, pages = _build(project_dir, report_dir, tmp_path, [style, {}])
    colour = settings.report_template(catalog_roots.catalog_root())["theme"]["colors"]["accent"]
    styled, ordinary = pages[0]

    assert _properties(styled, "objects", "label")["fontColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == f"'{colour}'"
    assert "shapeCustomRectangle" not in ordinary["objects"] and "border" not in ordinary["visualContainerObjects"]


@pytest.mark.parametrize(
    ("style", "message"),
    [
        ({"unexpected": True}, "figure.unexpected"),
        ({"objects": []}, "figure.objects"),
        ({"container": {"border": [{}]}}, "properties"),
        ({"objects": {"value": [{"properties": {"fontSize": 0}}]}}, "fontSize"),
        ({"objects": {"value": [{"properties": {"fontSize": True}}]}}, "fontSize"),
        ({"objects": {"label": [{"properties": {"fontSize": "large"}}]}}, "fontSize"),
        ({"objects": {"label": [{"properties": {"fontSize": "12pt"}}]}}, "fontSize"),
        ({"objects": {"shapeCustomRectangle": [{"properties": {"rectangleRoundedCurve": -1}}]}}, "rectangleRoundedCurve"),
        ({"objects": {"spacing": [{"properties": {"verticalSpacing": -1}}]}}, "verticalSpacing"),
        ({"container": {"border": [{"properties": {"radius": True}}]}}, "radius"),
        ({"objects": {"value": [{"properties": {"fontColor": {"solid": "{{colors.missing}}"}}}]}}, "names no theme value"),
        ({"label_text": []}, "label_text"),
        ({"label_text": {"fontSize": "10pt"}}, "not a label text setting"),
        ({"label_text": {"transform": "random"}}, "transform"),
        ({"label_text": {"character_spacing": "  "}}, "character_spacing"),
    ],
)
def test_invalid_figure_settings_are_refused_without_writing(catalog_root, style, message):
    folder = catalog_records.report_template_dir(catalog_root)
    before = {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}
    with pytest.raises(SpecError, match=message):
        settings.set_values(folder, {"layout": {"slots": [_slot(0, style)]}})
    assert {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()} == before


def test_figure_settings_belong_to_figure_slots(catalog_root):
    folder = catalog_records.report_template_dir(catalog_root)
    with pytest.raises(SpecError, match="belongs only to a figure slot"):
        settings.set_values(folder, {"layout": {"slots": [{**_slot(0, _style()), "role": "slicer"}]}})


def test_slot_reader_preserves_the_figure_design():
    style = _style()
    assert slots.read([_slot(0, style)])[0].figure == style


def test_staged_figures_pass_the_report_validator(project_dir, report_dir, tmp_path):
    cli = shutil.which("powerbi-report-author")
    if not cli:
        pytest.skip("powerbi-report-author not installed")
    built, _ = _build(project_dir, report_dir, tmp_path, [_style(), _style(10, "aboveValue", "right")], ["Revenue", "Orders"])
    out = tmp_path / "validate.json"
    subprocess.run([cli, "validate", str(published_tree(built["folder"], tmp_path)), "--out", str(out)], capture_output=True, text=True, check=False)
    data = json.loads(out.read_text())["data"]
    errors = {code: group for code, group in data.get("diagnostics", {}).items() if group["severity"] == "error" and code != "PBIR_PLATFORM_MISSING"}
    assert not errors, {code: group["items"][0].get("message") for code, group in errors.items()}
