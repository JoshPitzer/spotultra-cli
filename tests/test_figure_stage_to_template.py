import json

import pytest
from pbip_test_support import published_tree
from PIL import Image, ImageDraw
from visual_test_support import prebound_catalog, template_rules

from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import state as example_state
from spotultra.commands.design.example.figures import checks as figure_checks
from spotultra.commands.design.example.figures import styles as figure_styles
from spotultra.commands.design.templates import report_template
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core import settings
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import templates as catalog_templates
from spotultra.core.model import spec as model_spec
from spotultra.core.report import slots, writer
from spotultra.errors import ProjectError, SpecError

CARDS = [[20, 20, 200, 150], [220, 20, 400, 150]]
VALUE = {"fontFamily": "Segoe UI, sans-serif", "fontSize": "20pt", "fontWeight": "bold", "transform": "none", "character_spacing": ""}
LABEL = {**VALUE, "fontSize": "11pt", "fontWeight": "normal"}


def _choices():
    return [
        {
            "box": CARDS[0],
            "radius": 0,
            "shadow": False,
            "padding": 20,
            "spacing": 16,
            "vertical_alignment": "middle",
            "label_position": "belowValue",
            "value": {"box": [40, 45, 100, 75], "alignment": "left", "typography": VALUE},
            "label": {"box": [40, 105, 130, 120], "alignment": "left", "typography": LABEL},
        },
        {
            "box": CARDS[1],
            "radius": 12,
            "shadow": False,
            "padding": 12,
            "spacing": 8,
            "vertical_alignment": "top",
            "label_position": "aboveValue",
            "value": {"box": [250, 90, 320, 120], "alignment": "center", "typography": VALUE},
            "label": {"box": [250, 45, 340, 60], "alignment": "center", "typography": LABEL},
        },
    ]


def _stage(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    image = Image.new("RGB", (440, 240), "#F3F4F5")
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 20, 199, 149), fill="#FFFFFF")
    draw.rounded_rectangle((220, 20, 399, 149), radius=12, fill="#E8F2E8")
    for chosen in _choices():
        for role, colour in (("value", "#1C2D3E"), ("label", "#527DA6")):
            box = chosen[role]["box"]
            draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=colour)
    path = tmp_path / "figures.png"
    image.save(path)
    identity = example.run(None, None, str(path), None, None)["example"]
    example.run(identity, "canvas", None, "0,0,440,240", None)
    example.run(identity, "background", None, None, None, colour="#F3F4F5")
    for layer in ("header", "navigation", "slicers", "chart-area", "controls"):
        example.run(identity, "layers", None, "none", layer)
    example.run(identity, "layers", None, None, "figures", regions=json.dumps(CARDS))
    example.run(identity, "layers", None, None, "figures", chosen_elements=json.dumps(CARDS))
    return identity, catalog_examples.example_stage(catalog_root, identity)


def _property(visual, group, key, container=False):
    entries = visual["visualContainerObjects" if container else "objects"][group]
    entry = next((item for item in entries if item.get("selector") == {"id": "default"}), entries[0])
    return entry["properties"][key]["expr"]["Literal"]["Value"]


def test_figure_interpretation_is_required_before_review_and_invalid_choices_preserve_stage(catalog_root, tmp_path, monkeypatch):
    identity, stage = _stage(catalog_root, tmp_path, monkeypatch)
    state = example_state.state(catalog_root, identity)
    assert state["undecided"] == ["figures"] and state["font_stacks"]
    assert len(state["design_choices"]["figures"]["candidates"]) == 2
    assert "--design" in state["next"]
    with pytest.raises(ProjectError, match="design choices"):
        example.run(identity, "review", None, None, None)
    before = (stage / example_staging.STAGE_FILE).read_bytes()
    wrong = _choices()
    wrong[0].pop("radius")
    with pytest.raises(ProjectError, match="--design"):
        example.run(identity, "layers", None, None, "figures", design=json.dumps(wrong))
    assert (stage / example_staging.STAGE_FILE).read_bytes() == before


def test_interpreted_figure_image_defines_native_cards_without_promotion_inference(catalog_root, project_dir, report_dir, tmp_path, monkeypatch):
    identity, stage = _stage(catalog_root, tmp_path, monkeypatch)
    result = example.run(identity, "layers", None, None, "figures", design=json.dumps(_choices()))
    assert result["undecided"] == []
    saved = example_staging.manifest(stage)["targets"]["canvas-figures"]
    assert saved["design"][0]["radius"] == 0 and saved["design"][0]["label_position"] == "belowValue"
    assert saved["figure_styles"] and figure_checks.problems(saved) == []
    example.run(identity, "review", None, None, None)

    def no_pixel_work(*args, **kwargs):
        pytest.fail("template creation must consume saved figure interpretation")

    monkeypatch.setattr(figure_styles, "materialize", no_pixel_work)
    made = report_template.run("new", None, name="Interpreted figures", staged=identity)
    folder = catalog_templates.locate_report_template(catalog_root, made["report_template"])
    template = settings.report_template_in(folder)
    assert [item["figure"] for item in template["layout"]["slots"]] == [item["style"] for item in saved["figure_styles"]]
    assert template["layout"]["canvas"]["radius"] == 8
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    (report_dir / "report.yaml").write_text("name: Shop Report\npages:\n  - name: Overview\n    figures: [Revenue, Orders]\n")
    built = writer.write(
        writer.load(report_dir / "report.yaml"), model, tmp_path / "out", template, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111"
    )
    cards = sorted(
        (json.loads(path.read_text()) for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")),
        key=lambda item: item["position"]["x"],
    )
    first, second = (item["visual"] for item in cards)
    assert first["visualType"] == second["visualType"] == "cardVisual"
    assert _property(first, "border", "radius", True) == "0D"
    assert _property(second, "border", "radius", True) == "12D"
    assert _property(first, "shapeCustomRectangle", "tileShape") == "'rectangle'"
    assert _property(first, "label", "position") == "'belowValue'"
    assert _property(second, "label", "position") == "'aboveValue'"
    assert _property(first, "value", "horizontalAlignment") == _property(first, "label", "horizontalAlignment") == "'left'"
    assert _property(second, "value", "horizontalAlignment") == "'center'"
    assert first["objects"]["label"][0]["properties"]["fontColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'#527DA6'"
    assert "referenceLabel" not in first["objects"]
    assert first["query"]["queryState"]["Data"]["projections"][0]["field"]["Measure"]["Property"] == "Revenue"


def test_render_retains_figure_interpretation_and_changed_card_geometry_invalidates_it(catalog_root, tmp_path, monkeypatch):
    identity, stage = _stage(catalog_root, tmp_path, monkeypatch)
    example.run(identity, "layers", None, None, "figures", design=json.dumps(_choices()))
    before = example_staging.manifest(stage)["targets"]["canvas-figures"]["figure_styles"]
    example.run(identity, "render", None, None, None)
    assert example_staging.manifest(stage)["targets"]["canvas-figures"]["figure_styles"] == before
    example.run(identity, "layers", None, None, "figures", chosen_elements=json.dumps([CARDS[0]]))
    assert example_state.state(catalog_root, identity)["undecided"] == ["figures"]
    assert "figure_styles" not in example_staging.manifest(stage)["targets"]["canvas-figures"]


def test_preview_keeps_observed_simple_figure_structure_with_its_own_content():
    pool = {
        "name": "Preview",
        "pages": [{"name": "Overview"}],
        "figures": [{"Revenue": "Revenue", "with": ["Orders"]}],
        "slicers": ["Customer[Segment]"],
        "visuals": [{"text": "Body"}],
    }
    held = slots.read(
        [{"role": "figure", "x": 0, "y": 0, "width": 200, "height": 100, "figure": {"objects": {"label": [{"properties": {"position": "belowValue"}}]}}}]
    )
    model, bound = prebound_catalog()
    template = catalog_packaged.shipped_report_template()
    figures = preview_assembly.composed(pool, held, bound, template["rules"], bound.registry)["pages"][0]["figures"]
    assert figures == [bound.describe("card_revenue")["definition"]]
    assert figures[0] in model.measures()


def test_reviewed_composite_parts_render_with_bound_preview_measures(catalog_root, tmp_path, monkeypatch):
    identity, _ = _stage(catalog_root, tmp_path, monkeypatch)
    first, second = _choices()
    first["components"] = [
        {"id": "badge", "role": "status", "box": [110, 30, 192, 60], "parts": []},
        {"id": "ref", "role": "comparison_value", "box": [110, 65, 192, 91], "parts": []},
        {"id": "track", "role": "progress", "box": [32, 125, 189, 134], "parts": [], "fill": [32, 125, 40, 129], "track": [180, 125, 188, 129]},
        {"id": "other", "role": "unsupported", "box": [32, 135, 50, 144], "parts": [], "reason": "Custom drill icon"},
    ]
    example.run(identity, "layers", None, None, "figures", design=json.dumps([first, second]))
    measured = example.run(identity, "measure", None, None, "figures", crop=True)
    assert measured["coverage"][0]["unsupported_components"][0]["reason"] == "Custom drill icon"
    with Image.open(measured["parts_overlay"]) as overlay:
        assert overlay.size == (440, 240)
    reviewed = example.run(identity, "review", None, None, None)
    assert any("Custom drill icon" in text for text in reviewed["warnings_at_review"])
    made = report_template.run("new", None, name="Composite", staged=identity)
    template = settings.report_template_in(catalog_templates.locate_report_template(catalog_root, made["report_template"]))
    model, bound = prebound_catalog()
    report = preview_assembly.composed({"name": "Preview", "pages": [{"name": "One"}]}, slots.read(template["layout"]["slots"]), bound)
    result = writer.write(report, model, tmp_path / "out", preview_assembly.template_library(template, bound), "powerbi://example/Test")
    visuals = [json.loads(path.read_text())["visual"] for path in published_tree(result["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]
    progress = next(item for item in visuals if item["visualType"] == "hundredPercentStackedBarChart")
    progress_fields = [p["field"]["Measure"]["Property"] for p in progress["query"]["queryState"]["Y"]["projections"]]
    assert progress_fields == ["Revenue", "Remaining Sales Target"]
    assert "selector" not in progress["visualContainerObjects"]["padding"][0]
    cards = [item["query"]["queryState"]["Data"]["projections"][0]["field"]["Measure"]["Property"] for item in visuals if item["visualType"] == "cardVisual"]
    assert "Sales Status" in cards and "Target" in cards
    assert any("Custom drill icon" in note for note in result["warnings"])
    assert any("suppress the bar" in note for note in result["warnings"])
    del report["pages"][0]["figures"][0]["components"]["badge"]
    with pytest.raises(SpecError, match="requires bindings"):
        writer.write(report, model, tmp_path / "missing", template, "powerbi://example/Test")
