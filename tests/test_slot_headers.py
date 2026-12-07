import copy
import json

import pytest
from pbip_test_support import published_tree
from PIL import Image
from visual_test_support import template_rules

from spotultra.cli import app
from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.catalog import templates as catalog_templates
from spotultra.core.model import spec as model_spec
from spotultra.core.report import headers, writer
from spotultra.errors import SpecError

FONT = {
    "fontFamily": "Arial, sans-serif",
    "fontSize": "10pt",
    "fontWeight": "bold",
    "fontStyle": "normal",
    "textDecoration": "none",
    "transform": "none",
    "character_spacing": "",
    "color": "#F4F5FC",
    "alignment": "center",
}


def _entry(**properties):
    return [{"properties": properties}]


def _group():
    return {
        "surface": {
            "objects": {
                "shape": _entry(tileShape="rectangleRoundedByPixel", rectangleRoundedCurve=4),
                "fill": _entry(show=True, fillColor={"solid": "#422AB8"}, transparency=0),
                "outline": _entry(show=False),
            },
            "container": {
                "title": _entry(show=False),
                "background": _entry(show=False),
                "border": _entry(show=False),
                "dropShadow": _entry(show=False),
            },
        },
        "items": [
            {"id": "metadata_caption", "kind": "text", "box": [80, 30, 400, 55], "style": dict(FONT), "content": {"text": "Current update"}},
            {
                "id": "metadata_value",
                "kind": "text",
                "box": [80, 60, 400, 90],
                "style": dict(FONT),
                "content": {"intent": "model metadata", "binding": None, "preview": "Example update time"},
            },
            {"id": "metadata_mark", "kind": "image", "box": [35, 40, 65, 70], "asset": "header-symbol.png"},
        ],
    }


def _slot(group):
    return {"role": "header", "x": 24, "y": 24, "width": 420, "height": 76, "header": group}


def _build(project_dir, tmp_path, group=None, *, outline=True, bindings=None, assets=True):
    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
    if assets:
        symbol = tmp_path / "header-symbol.png"
        Image.new("RGBA", (30, 30), "#422AB8").save(symbol)
        catalog_content.add_asset(folder, symbol)
    settings.set_values(folder, {"layout": {"slots": [_slot(group or _group())]}})
    template = settings.report_template_in(folder)
    before = copy.deepcopy(template)
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = {"name": "Metadata preview", "pages": [{"name": "Overview", **({"headers": bindings} if bindings is not None else {})}]}
    original = copy.deepcopy(spec)
    built = writer.write(spec, model, tmp_path / "out", template, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111", outline=outline)
    assert template == before and spec == original
    visuals = [json.loads(path.read_text()) for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]
    return built, sorted(visuals, key=lambda item: item["position"]["z"])


def _literal(properties, name):
    return properties[name]["expr"]["Literal"]["Value"]


def _props(visual, group, *, container=False):
    return visual["visualContainerObjects" if container else "objects"][group][0]["properties"]


def test_report_guide_lists_dynamic_header_bindings_from_each_group(catalog_root, tmp_path, monkeypatch, capsys):
    catalog_templates.new_report_template(catalog_root, "Metadata panels")
    folder = catalog_templates.locate_report_template(catalog_root, "Metadata panels")
    symbol = tmp_path / "header-symbol.png"
    Image.new("RGBA", (30, 30), "#422AB8").save(symbol)
    catalog_content.add_asset(folder, symbol)
    first = _group()
    second = _group()
    value = second["items"][1]
    value.update(id="sales_total", box=[80, 150, 400, 180])
    value["content"].update(intent="Gross sales", binding="Revenue")
    second["items"] = [value]
    settings.set_values(folder, {"layout": {"slots": [_slot(first), {**_slot(second), "y": 144}]}})

    monkeypatch.chdir(catalog_root)
    app.main(["guide", "report", "--report-template", "Metadata panels"])
    guide = capsys.readouterr().out
    assert any(
        "headers.metadata_value" in line and "model metadata" in line and "required" in line.lower() and "measure" in line for line in guide.splitlines()
    )
    assert any("headers.sales_total" in line and "Gross sales" in line and "Revenue" in line and "default" in line.lower() for line in guide.splitlines())
    assert "metadata_caption" not in guide and "metadata_mark" not in guide


def test_preview_renders_saved_header_surface_text_and_image_without_placeholder(project_dir, tmp_path):
    built, visuals = _build(project_dir, tmp_path)
    shape, caption, sample, image = [item["visual"] for item in visuals]
    assert [item["visualType"] for item in (shape, caption, sample, image)] == ["shape", "textbox", "textbox", "image"]
    assert _literal(_props(shape, "shape"), "rectangleRoundedCurve") == "4L"
    assert _props(shape, "fill")["fillColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'#422AB8'"
    paragraph = _props(caption, "general")["paragraphs"][0]
    assert paragraph["textRuns"][0]["value"] == "Current update"
    assert paragraph["horizontalTextAlignment"] == "center"
    assert _props(sample, "general")["paragraphs"][0]["textRuns"][0]["value"] == "Example update time"
    assert any("metadata_value" in note and "sample" in note for note in built["warnings"])
    assert _props(image, "general")["imageUrl"]["expr"]["ResourcePackageItem"]["ItemName"] == "header-symbol.png"
    tree = published_tree(built["folder"], tmp_path)
    registered = tree / "StaticResources" / "RegisteredResources" / "header-symbol.png"
    assert registered.is_file()
    report = json.loads((tree / "definition/report.json").read_text())
    assert any(item["name"] == "header-symbol.png" for item in report["resourcePackages"][0]["items"])
    assert [(item["position"]["x"], item["position"]["y"]) for item in visuals] == [(24, 24), (80, 30), (80, 60), (35, 40)]
    assert all(_literal(_props(item, "dropShadow", container=True), "show") == "false" for item in (shape, caption, sample, image))


def test_real_header_requires_dynamic_content_binding_instead_of_copying_sample(project_dir, tmp_path):
    with pytest.raises(SpecError, match=r"metadata_value.*requires a report measure binding"):
        _build(project_dir, tmp_path, outline=False)


@pytest.mark.parametrize("inline", [False, True])
def test_header_binding_uses_current_measure_and_retains_appearance(project_dir, tmp_path, inline):
    group = _group()
    if inline:
        group["items"][1]["content"]["binding"] = "Revenue"
    built, visuals = _build(project_dir, tmp_path, group, outline=False, bindings=None if inline else {"metadata_value": "Revenue"})
    value = visuals[2]["visual"]
    assert value["visualType"] == "cardVisual"
    assert value["query"]["queryState"]["Data"]["projections"][0]["field"]["Measure"]["Property"] == "Revenue"
    properties = _props(value, "value")
    assert _literal(properties, "fontSize") == "10.0D"
    assert _literal(properties, "horizontalAlignment") == "'center'"
    assert properties["fontColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'#F4F5FC'"
    assert not any("sample" in note for note in built["warnings"])


@pytest.mark.parametrize(
    ("bindings", "message"),
    [
        ({"unknown": "Revenue"}, "does not name dynamic text"),
        ({"metadata_caption": "Revenue"}, "does not name dynamic text"),
        ({"metadata_value": "Customer[Segment]"}, "must bind a measure"),
        ({"metadata_value": "Missing measure"}, "unknown measure"),
        ({"metadata_value": True}, "nonempty measure name"),
    ],
)
def test_invalid_header_bindings_are_actionable(project_dir, tmp_path, bindings, message):
    with pytest.raises(SpecError, match=message):
        _build(project_dir, tmp_path, bindings=bindings)


def test_missing_header_definition_is_refused_before_anonymous_preview(catalog_root):
    folder = catalog_records.report_template_dir(catalog_root)
    missing = {key: value for key, value in _slot(_group()).items() if key != "header"}
    with pytest.raises(SpecError, match="header"):
        settings.set_values(folder, {"layout": {"slots": [missing]}})


def test_missing_header_asset_is_refused_with_its_name(project_dir, tmp_path):
    with pytest.raises(SpecError, match=r"header-symbol\.png"):
        _build(project_dir, tmp_path, assets=False)


def test_header_native_helpers_do_not_modify_saved_styles():
    group = _group()
    before = copy.deepcopy(group)
    assert headers.definition_problems(group, [24, 24, 444, 100]) == []
    headers.surface(group["surface"])
    headers.child(group["items"][0], "Actual content")
    headers.child(group["items"][2])
    assert group == before


@pytest.mark.parametrize("value", [None, {}, {"surface": {}, "items": []}, {"surface": {}, "items": [{"kind": "button"}]}])
def test_incomplete_header_groups_are_refused(value):
    assert headers.definition_problems(value)


@pytest.mark.parametrize("radius", [None, True, -1, 1.5])
def test_header_shape_geometry_requires_whole_pixel_values(radius):
    group = _group()
    group["surface"]["objects"]["shape"][0]["properties"]["rectangleRoundedCurve"] = radius
    assert any("whole number" in problem for problem in headers.definition_problems(group))


@pytest.mark.parametrize(("key", "value"), [("transform", "upper"), ("character_spacing", " ")])
def test_dynamic_header_text_cannot_silently_drop_unrenderable_transforms(key, value):
    group = _group()
    group["items"][1]["style"][key] = value
    assert any("dynamic text requires" in problem for problem in headers.definition_problems(group))


def test_header_fills_only_appearance_and_preserves_literal_braces_and_newlines(project_dir, tmp_path):
    group = _group()
    group["surface"]["objects"]["shape"][0]["properties"]["rectangleRoundedCurve"] = "{{layout.canvas.radius}}"
    group["surface"]["objects"]["fill"][0]["properties"]["fillColor"] = {"solid": "{{colors.accent_dark}}"}
    for item in group["items"][:2]:
        item["style"].update(fontFamily="{{fonts.family}}", fontSize="{{fonts.heading}}", color="{{colors.panel}}")
    group["items"][0]["content"]["text"] = "{{colors.ink}}\nLiteral caption"
    group["items"][1]["content"].update(intent="metadata {{opaque.intent}}", preview="Preview {{opaque.value}}\nNext line")
    before = copy.deepcopy(group)
    _, visuals = _build(project_dir, tmp_path, group)
    assert group == before
    template = settings.report_template_in(catalog_records.report_template_dir(catalog_roots.catalog_root()))
    shape, literal, sample, _ = [item["visual"] for item in visuals]
    assert _literal(_props(shape, "shape"), "rectangleRoundedCurve") == f"{template['layout']['canvas']['radius']}L"
    assert _props(shape, "fill")["fillColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == f"'{template['theme']['colors']['accent_dark']}'"
    paragraphs = _props(literal, "general")["paragraphs"]
    assert [paragraph["textRuns"][0]["value"] for paragraph in paragraphs] == ["{{colors.ink}}", "Literal caption"]
    assert paragraphs[0]["textRuns"][0]["textStyle"]["fontFamily"] == template["theme"]["fonts"]["family"]
    assert paragraphs[0]["textRuns"][0]["textStyle"]["fontSize"] == template["theme"]["fonts"]["heading"]
    assert paragraphs[0]["textRuns"][0]["textStyle"]["color"] == template["theme"]["colors"]["panel"]
    assert [paragraph["textRuns"][0]["value"] for paragraph in _props(sample, "general")["paragraphs"]] == ["Preview {{opaque.value}}", "Next line"]
