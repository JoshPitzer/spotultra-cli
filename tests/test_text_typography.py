import json

import pytest
from pbip_test_support import published_tree
from text_test_support import ENCODING
from visual_test_support import template_rules

from spotultra.core import settings
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import pbir, writer
from spotultra.core.report.template import text_runs as template_text_runs
from spotultra.errors import SpecError

TYPOGRAPHY = {"fontSize": "20pt", "fontFamily": "Arial, sans-serif", "fontWeight": "normal", "transform": "upper", "character_spacing": "\u2009"}


@pytest.mark.parametrize(
    ("style", "words"),
    [
        (TYPOGRAPHY, "S\u2009A\u2009L\u2009E\u2009S R\u2009E\u2009V\u2009I\u2009E\u2009W"),
        ({**TYPOGRAPHY, "fontSize": "11pt", "fontWeight": "bold", "transform": "lower", "character_spacing": ""}, "sales review"),
    ],
)
def test_report_titles_use_the_templates_typography_with_the_reports_own_words(project_dir, report_dir, tmp_path, style, words):
    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
    settings.set_values(folder, {"styles": {"text_runs": {"page_title": style}}})
    (report_dir / "report.yaml").write_text("name: Shop Report\npages:\n  - name: Sales Review\n    figures: [Revenue]\n")
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    built = writer.write(
        writer.load(report_dir / "report.yaml"),
        model,
        tmp_path / "out",
        settings.report_template(catalog_roots.catalog_root()),
        "powerbi://example/Test",
        "11111111-1111-1111-1111-111111111111",
    )
    visuals = [
        json.loads(path.read_text(encoding=ENCODING)) for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")
    ]
    text = next(visual["visual"] for visual in visuals if visual["visual"]["visualType"] == "textbox")
    run = text["objects"]["general"][0]["properties"]["paragraphs"][0]["textRuns"][0]
    assert run["value"] == words
    assert {key: run["textStyle"][key] for key in ("fontSize", "fontFamily", "fontWeight")} == {
        key: style[key] for key in ("fontSize", "fontFamily", "fontWeight")
    }
    assert "transform" not in run["textStyle"] and "character_spacing" not in run["textStyle"]


def test_character_spacing_preserves_word_whitespace_and_joined_characters():
    result = pbir.run("Cafe\u0301  👩\u200d💻\tGo\n👍🏽!", {"character_spacing": "\u200a"})
    assert result == {"value": "C\u200aa\u200af\u200ae\u0301  👩\u200d💻\tG\u200ao\n👍🏽\u200a!", "textStyle": {}}


def test_character_spacing_preserves_regional_flags_and_emoji_tag_sequences():
    tagged_flag = "\U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f"
    result = pbir.run(f"🇺🇸🇬🇧 {tagged_flag}!", {"character_spacing": "\u2009"})
    assert result["value"] == f"🇺🇸\u2009🇬🇧 {tagged_flag}\u2009!"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("fontSize", "0pt"),
        ("fontSize", 20),
        ("fontSize", "24px"),
        ("fontFamily", "{{fonts.family}}"),
        ("fontFamily", " "),
        ("fontFamily", "Segoe UI"),
        ("fontFamily", "Arial, 'sans-serif'"),
        ("fontFamily", ", sans-serif"),
        ("fontWeight", "medium"),
        ("fontWeight", 400),
        ("fontStyle", "slanted"),
        ("transform", "capitalize"),
        ("character_spacing", "-"),
        ("character_spacing", "\t"),
        ("letterSpacing", "2px"),
    ],
)
def test_recorded_typography_rejects_invalid_or_unsupported_properties(key, value):
    problems = template_text_runs.text_run_problems({**TYPOGRAPHY, key: value}, require_typography=True)
    assert problems and any(problem.startswith(f".{key}`") for problem in problems)


def test_typography_decisions_are_explicit_and_template_slots_still_validate():
    assert template_text_runs.text_run_problems(TYPOGRAPHY, require_typography=True) == []
    assert template_text_runs.text_run_problems({}) == []
    missing = template_text_runs.text_run_problems({}, require_typography=True)
    assert len(missing) == 5 and all("is required" in problem for problem in missing)
    assert template_text_runs.text_run_problems({"fontSize": "{{fonts.page_title}}", "fontFamily": "{{fonts.family}}"}) == []
    assert template_text_runs.text_run_problems({"fontSize": "24px"}) == []
    assert template_text_runs.text_run_problems({"fontFamily": "Segoe UI"}) == []
    assert pbir.points("24px") == pbir.points("18pt") == 18


@pytest.mark.parametrize("family", ["'Segoe UI', wf_segoe-ui_normal, helvetica, arial, sans-serif", "Arial, sans-serif", *template_text_runs.FONT_FALLBACKS])
def test_recorded_typography_requires_a_service_font_stack_or_generic_family(family):
    assert template_text_runs.text_run_problems({**TYPOGRAPHY, "fontFamily": family}, require_typography=True) == []


def test_template_settings_refuse_unsupported_spacing_without_writing(catalog_root):
    folder = catalog_records.report_template_dir(catalog_root)
    before = (folder / "styles.yaml").read_bytes()
    with pytest.raises(SpecError, match=r"text_runs.page_title.letterSpacing"):
        settings.set_values(folder, {"styles": {"text_runs": {"page_title": {"letterSpacing": "2px"}}}})
    assert (folder / "styles.yaml").read_bytes() == before
