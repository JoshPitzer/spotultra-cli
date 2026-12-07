import json

from pbip_test_support import published_tree
from text_test_support import ENCODING
from visual_test_support import template_rules

from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import writer

PAGE = "name: Shop Report\npages:\n  - name: Overview\n    subtitle: Every region this year\n    figures: [Revenue]\n"
TITLE = {"role": "title", "x": 30, "y": 20, "width": 592, "height": 44}
FIGURE = {"role": "figure", "x": 200, "y": 160, "width": 300, "height": 100}


def _texts(project_dir, report_dir, tmp_path, held: list[dict]) -> list[dict]:
    settings.set_values(catalog_records.report_template_dir(catalog_roots.catalog_root()), {"layout": {"slots": held}})
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    (report_dir / "report.yaml").write_text(PAGE)
    built = writer.write(
        writer.load(report_dir / "report.yaml"),
        model,
        tmp_path / "out",
        settings.report_template(catalog_roots.catalog_root()),
        "powerbi://example/Test",
        "11111111-1111-1111-1111-111111111111",
    )
    first = sorted(published_tree(built["folder"], tmp_path).glob("definition/pages/*"))[0]
    found = [json.loads(path.read_text()) for path in first.glob("visuals/*/visual.json")]
    return sorted((visual for visual in found if visual["visual"]["visualType"] == "textbox"), key=lambda visual: visual["position"]["y"])


def _words(text: dict) -> list[str]:
    return [run["value"] for paragraph in text["visual"]["objects"]["general"][0]["properties"]["paragraphs"] for run in paragraph["textRuns"]]


def test_the_title_and_subtitle_are_separate_text_boxes_filling_their_slots(project_dir, report_dir, tmp_path):
    subtitle_slot = {"role": "subtitle", "x": 30, "y": 64, "width": 592, "height": 24}
    title, subtitle = _texts(project_dir, report_dir, tmp_path, [TITLE, subtitle_slot, FIGURE])

    assert _words(title) == ["Overview"] and _words(subtitle) == ["Every region this year"]
    for text, slot in ((title, TITLE), (subtitle, subtitle_slot)):
        assert {key: text["position"][key] for key in ("x", "y", "width", "height")} == {key: slot[key] for key in ("x", "y", "width", "height")}
        padding = text["visual"]["visualContainerObjects"]["padding"][0]["properties"]
        assert {side: padding[side]["expr"]["Literal"]["Value"] for side in padding} == dict.fromkeys(("top", "bottom", "left", "right"), "0D")


def test_a_template_without_a_subtitle_slot_draws_no_subtitle(project_dir, report_dir, tmp_path):
    texts = _texts(project_dir, report_dir, tmp_path, [TITLE, FIGURE])

    assert [_words(text) for text in texts] == [["Overview"]]


def test_slotted_text_fit_uses_each_pages_replacement_after_transform_and_spacing(project_dir, tmp_path):
    root = catalog_roots.catalog_root()
    template = catalog_content.report_template(root)
    template["layout"]["slots"] = [{"role": "title", "x": 24, "y": 20, "width": 52, "height": 32}]
    template["styles"]["text_runs"]["page_title"].update(fontFamily="monospace", fontSize="12pt", transform="upper", character_spacing="\u2009")
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    report = {"name": "Fit", "pages": [{"name": "Go"}, {"name": "ßßßßß"}]}
    built = writer.write(report, model, tmp_path, template, "powerbi://example/Test")
    assert len(built["warnings"]) == 1
    warning = built["warnings"][0]
    assert "page 'ßßßßß' title" in warning and "52px-wide slot" in warning and "px wide and needs" in warning
    visuals = [
        json.loads(path.read_text(encoding=ENCODING)) for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")
    ]
    assert sorted(_words(visual)[0] for visual in visuals) == ["G\u2009O", "\u2009".join("S" * 10)]
    assert all(visual["position"]["width"] == 52 and visual["position"]["height"] == 32 for visual in visuals)


def test_wider_and_taller_reviewed_subtitle_slots_accept_the_same_replacement(project_dir, tmp_path):
    library = catalog_content.report_template(catalog_roots.catalog_root())
    library["styles"]["text_runs"]["page_subtitle"].update(fontSize="12pt", fontFamily="monospace")
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = {"name": "Line wrapping", "pages": [{"name": "Short", "subtitle": "Forecast by region"}]}
    for width, height, overflow in [(64, 32, True), (64, 160, False), (400, 32, False)]:
        library["layout"]["slots"] = [{"role": "subtitle", "x": 24, "y": 10, "width": width, "height": height}]
        result = writer.write(spec, model, tmp_path, library, "powerbi://example/Test")
        assert any("page 'Short' subtitle" in warning for warning in result["warnings"]) is overflow
