import json

import pytest
from pbip_test_support import published_tree
from PIL import Image, ImageDraw
from text_test_support import read_utf8
from visual_test_support import template_rules

from spotultra.commands.design.example import arrangement as example_arrangement
from spotultra.commands.design.example import command as example
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example import state as example_state
from spotultra.commands.design.templates import report_template
from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import templates as catalog_templates
from spotultra.core.model import spec as model_spec
from spotultra.core.report import writer
from spotultra.errors import ProjectError

TITLE = [20, 10, 300, 38]
SUBTITLE = [20, 45, 300, 63]
PLAIN = {"fontFamily": "Arial, sans-serif", "fontSize": "18pt", "fontWeight": "normal", "transform": "none", "character_spacing": ""}


def _named(catalog_root, tmp_path, monkeypatch):
    monkeypatch.chdir(catalog_root)
    image = Image.new("RGB", (400, 240), "#243654")
    draw = ImageDraw.Draw(image)
    draw.text((20, 10), "Reference heading", fill="white")
    draw.text((20, 45), "Reference subtitle", fill="white")
    draw.rectangle((20, 100, 219, 179), fill="white")
    path = tmp_path / "reference.png"
    image.save(path)
    identity = example.run(None, None, str(path), None, None)["example"]
    example.run(identity, "canvas", None, "0,0,400,240", None)
    example.run(identity, "background", None, None, None)
    for layer in ("navigation", "slicers", "chart-area", "controls"):
        example.run(identity, "layers", None, "none", layer)
    example.run(identity, "layers", None, "20,100,220,180", "figures")
    figure = {
        "box": [20, 100, 220, 180],
        "radius": 0,
        "shadow": False,
        "padding": 20,
        "spacing": 0,
        "vertical_alignment": "middle",
        "label_position": "belowValue",
        "label": None,
        "value": {"box": [40, 120, 200, 160], "alignment": "left", "typography": PLAIN},
    }
    example.run(identity, "layers", None, None, "figures", design=json.dumps([figure]))
    example.run(identity, "layers", None, "12,4,380,72", "header")
    example.run(identity, "layers", None, None, "header", chosen_elements=json.dumps([TITLE, SUBTITLE]))
    example.run(identity, "layers", None, None, "header", names=json.dumps({"title": TITLE, "subtitle": SUBTITLE}))
    return identity


def _set_typography(identity, title=None):
    return example.run(identity, "layers", None, None, "header", typography=json.dumps({"title": title or PLAIN, "subtitle": {**PLAIN, "fontSize": "10pt"}}))


def test_missing_typography_blocks_review_and_template_generation(catalog_root, tmp_path, monkeypatch):
    identity = _named(catalog_root, tmp_path, monkeypatch)
    state = example_state.state(catalog_root, identity)
    assert state["untyped"] == ["header (title, subtitle)"] and "--typography" in state["next"]
    assert state["font_stacks"]["family"] == catalog_content.read_report_template(catalog_records.report_template_dir(catalog_root))["theme"]["fonts"]["family"]
    with pytest.raises(ProjectError, match="review comes after typography"):
        example.run(identity, "review", None, None, None)
    stage = catalog_examples.example_stage(catalog_root, identity)
    record = example_staging.manifest(stage)
    record[example_staging.REVIEWED] = "unverified"
    example_staging.write(stage, record)
    with pytest.raises(ProjectError, match="no reviewed typography"):
        example_arrangement.arrangement(catalog_root, identity)
    assert example_state.state(catalog_root, identity)["reviewed"] is None


@pytest.mark.parametrize(
    ("style", "expected"),
    [
        (PLAIN, "New report"),
        ({**PLAIN, "fontWeight": "bold", "transform": "upper", "character_spacing": "\u2009"}, "N\u2009E\u2009W R\u2009E\u2009P\u2009O\u2009R\u2009T"),
    ],
)
def test_reviewed_typography_flows_from_example_to_template_to_new_report(catalog_root, project_dir, report_dir, tmp_path, monkeypatch, style, expected):
    identity = _named(catalog_root, tmp_path, monkeypatch)
    _set_typography(identity, style)
    example.run(identity, "review", None, None, None)
    made = report_template.run("new", None, name="Reviewed design", staged=identity)
    folder = catalog_templates.locate_report_template(catalog_root, made["report_template"])
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    (report_dir / "report.yaml").write_text("name: New Report\npages:\n  - name: New report\n    subtitle: New subtitle\n    figures: [Revenue]\n")
    built = writer.write(
        writer.load(report_dir / "report.yaml"),
        model,
        tmp_path / "out",
        settings.report_template_in(folder),
        "powerbi://example/Test",
        "11111111-1111-1111-1111-111111111111",
    )
    visuals = [json.loads(read_utf8(path)) for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]
    text = sorted((item for item in visuals if item["visual"]["visualType"] == "textbox"), key=lambda item: item["position"]["y"])
    assert text[0]["position"]["y"] + text[0]["position"]["height"] <= text[1]["position"]["y"]
    runs = [item["visual"]["objects"]["general"][0]["properties"]["paragraphs"][0]["textRuns"][0] for item in text]
    assert [run["value"] for run in runs] == [expected, "New subtitle"]
    assert runs[0]["textStyle"]["fontSize"] == style["fontSize"] and runs[0]["textStyle"]["fontWeight"] == style["fontWeight"]
    assert runs[1]["textStyle"]["fontSize"] == "10pt"
    before = {path.name: path.read_bytes() for path in folder.glob("*.yaml")}
    report_template.run("set", made["report_template"], staged=identity)
    assert {name: (folder / name).read_bytes() for name in before} == before


def test_typography_edits_clear_review_and_changed_elements_require_new_choices(catalog_root, tmp_path, monkeypatch):
    identity = _named(catalog_root, tmp_path, monkeypatch)
    _set_typography(identity)
    example.run(identity, "review", None, None, None)
    _set_typography(identity, {**PLAIN, "fontSize": "19pt"})
    assert example_state.state(catalog_root, identity)["reviewed"] is None
    example.run(identity, "render", None, None, None)
    assert example_state.state(catalog_root, identity)["untyped"] == []
    example.run(identity, "layers", None, None, "header", names=json.dumps({"title": SUBTITLE, "subtitle": TITLE}))
    assert example_state.state(catalog_root, identity)["untyped"] == ["header (title, subtitle)"]


def test_incomplete_or_invalid_typography_leaves_the_reviewed_stage_unchanged(catalog_root, tmp_path, monkeypatch):
    identity = _named(catalog_root, tmp_path, monkeypatch)
    _set_typography(identity)
    example.run(identity, "review", None, None, None)
    path = catalog_examples.example_stage(catalog_root, identity) / example_staging.STAGE_FILE
    before = path.read_bytes()
    for wrong in ({"title": PLAIN}, {"title": {**PLAIN, "fontSize": "0pt"}, "subtitle": PLAIN}):
        with pytest.raises(ProjectError, match="--typography"):
            example.run(identity, "layers", None, None, "header", typography=json.dumps(wrong))
        assert path.read_bytes() == before
