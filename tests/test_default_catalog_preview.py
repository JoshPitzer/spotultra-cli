import json
from copy import deepcopy

import pytest
import yaml

from spotultra.commands.design.templates.library import loading as library_loading
from spotultra.commands.design.templates.library import references as library_references
from spotultra.commands.design.templates.library import terms as library_terms
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import records as catalog_records
from spotultra.core.report import writer
from spotultra.core.report.fields import Fields
from spotultra.core.report.theme import Theme
from spotultra.core.report.visuals.factory import VisualFactory
from spotultra.errors import SpecError


def _setup(root):
    template = catalog_content.read_report_template(catalog_records.report_template_dir(root))
    model, bound = library_loading.load(root)
    library = preview_assembly.template_library(template, bound)
    source = writer.load(catalog_content.preview_dir(root) / "report.yaml")
    return model, bound, library, source


def _holders(report):
    for page in report["pages"]:
        yield page
        if page.get("tooltip"):
            yield page["tooltip"]
        yield from page.get("views", [])


@pytest.mark.parametrize("enabled", [True, False])
def test_staged_preview_inherits_template_label_fit_and_card_tooltips(catalog_root, tmp_path, enabled):
    template = catalog_content.report_template(catalog_root)
    model, bound = library_loading.load(catalog_root)
    template["layout"]["slots"] = [
        {"role": "figure", "x": 48, "y": 48, "width": 20, "height": 80},
        {"role": "visual", "x": 400, "y": 48, "width": 480, "height": 320},
    ]
    template["rules"]["limits"]["label_fit"] = enabled
    template["rules"]["behaviour"]["charts_show_card_tooltips"] = enabled
    library = preview_assembly.template_library(template, bound)
    page = {"name": "Overview", "figures": [bound.describe("figures:card_cost")["definition"]], "visuals": [bound.describe("visuals:bar")["definition"]]}
    spec = {"name": "Staged", "pages": [page]}
    if enabled:
        with pytest.raises(SpecError, match="on one line"):
            writer.write(spec, model, tmp_path, library, "powerbi://example/Test", outline=True)
        library["layout"]["slots"][0]["width"] = 240
    built = writer.write(spec, model, tmp_path, library, "powerbi://example/Test", outline=True)
    charts = [json.loads(path.read_text())["visual"] for path in built["folder"].glob("definition/pages/*/visuals/*/visual.json")]
    chart = next(visual for visual in charts if visual["visualType"] == bound.describe("visuals:bar")["native"])
    tooltips = chart["query"]["queryState"].get("Tooltips", {}).get("projections", [])
    assert [item["field"] for item in tooltips] == ([Fields(model).ref("Cost").field()] if enabled else [])


@pytest.mark.parametrize("allow_tooltips", [False, True, None])
def test_showcase_tooltip_policy_respects_template_and_catalog_settings(catalog_root, allow_tooltips):
    path = catalog_content.preview_dir(catalog_root) / library_terms.CATALOG_FILE
    data = yaml.safe_load(path.read_text())
    if allow_tooltips is None:
        del data["report_defaults"]["allow_card_tooltip_projections"]
    else:
        data["report_defaults"]["allow_card_tooltip_projections"] = allow_tooltips
    path.write_text(yaml.safe_dump(data))
    template = catalog_content.report_template(catalog_root)
    _, bound = library_loading.load(catalog_root)
    for enabled in (False, True):
        template["rules"]["behaviour"]["charts_show_card_tooltips"] = enabled
        library = preview_assembly.template_library(template, bound)
        assert library["rules"]["behaviour"]["charts_show_card_tooltips"] is (enabled and allow_tooltips is not False)


def test_default_composition_selects_only_fixed_catalog_bindings_without_mutating_inputs(catalog_root):
    _, bound, _, source = _setup(catalog_root)
    before = deepcopy((source, bound.summary(), bound.report_defaults))
    resolved = library_references.report(source, bound)
    assert resolved["banner"] == bound.report_defaults["banner"]
    assert resolved["pages"][0]["headline"] == bound.report_defaults["headline"]
    assert any(page.get("tooltip") for page in source["pages"])
    assert any(page.get("views") for page in source["pages"])
    selections = []
    for original, compiled in zip(_holders(source), _holders(resolved), strict=True):
        for section in ("visuals", "figures", "strip", "slicers"):
            for selected, definition in zip(original.get(section, []), compiled.get(section, []), strict=True):
                if "text" in selected:
                    assert definition == selected
                    continue
                entry = bound.describe(selected["catalog"])
                selections.append(selected["catalog"])
                if section == "visuals":
                    assert entry["section"] == "visuals"
                    fixed = entry["definition"]
                    canonical = next(kind for kind in fixed if kind in bound.vocabulary)
                    actual_roles = {role: name for name, role in bound.registry[entry["id"]]["roles"].items()}
                    for name, role in bound.vocabulary[canonical]["roles"].items():
                        if name in fixed:
                            assert definition[actual_roles[role]] == fixed[name]
                    assert definition[entry["id"]] == selected.get("title", fixed[canonical])
                else:
                    assert entry["section"] == ("figures" if section == "strip" else section)
                    assert definition == entry["definition"]
    assert "visuals:key_influencers" in selections
    assert len(selections) > 30
    assert (source, bound.summary(), bound.report_defaults) == before


def test_default_preview_native_queries_equal_the_selected_catalog_queries(catalog_root, tmp_path):
    model, bound, library, source = _setup(catalog_root)
    resolved = library_references.report(source, bound)
    result = writer.write(resolved, model, tmp_path, library, "powerbi://example/Test", outline=True)
    emitted = [json.loads(path.read_text())["visual"] for path in result["folder"].glob("definition/pages/*/visuals/*/visual.json")]
    factory = VisualFactory(
        Theme.from_data(library["theme"], library["layout"], None, library["power-bi-theme"], library["styles"]),
        Fields(model),
        library["visuals"],
        library["rules"],
        catalog_defaults=library["catalog_defaults"],
        catalog_components=library["catalog_components"],
    )
    for holder in _holders(source):
        for section in ("visuals", "figures", "slicers"):
            for selected in holder.get(section, []):
                if "catalog" not in selected:
                    continue
                entry = bound.describe(selected["catalog"])
                definition = entry["definition"]
                expected = (
                    factory.card(definition, 600)
                    if section == "figures"
                    else factory.slicer(definition)[0]
                    if section == "slicers"
                    else factory.data_visual(definition, "catalog-proof")[0]
                )
                assert any(visual["visualType"] == expected["visualType"] and visual.get("query") == expected.get("query") for visual in emitted), selected
    assert result["warnings"] == []
    influencers = next(visual for visual in emitted if visual["visualType"] == "keyDriversVisual")
    fields = Fields(model)
    state = influencers["query"]["queryState"]
    assert state["Target"]["projections"][0]["field"] == fields.ref("Average Satisfaction Score").field()
    assert state["Details"]["projections"][0]["field"] == fields.ref("Customer Feedback[Response ID]").field()


def test_default_composition_applies_presentation_without_rebinding_a_catalog_visual(catalog_root):
    _, bound, _, _ = _setup(catalog_root)
    source = {
        "name": "Preview",
        "pages": [
            {
                "name": "Overview",
                "visuals": [{"catalog": "visuals:column_comparison", "title": "A caption", "subtitle": "Details", "labels": False, "width": 2}],
            }
        ],
    }
    before = deepcopy(source)
    resolved = library_references.report(source, bound)
    definition = resolved["pages"][0]["visuals"][0]
    assert definition["column_comparison"] == "A caption"
    assert definition["subtitle"] == "Details" and definition["labels"] is False and definition["width"] == 2
    assert definition["category"] == bound.describe("column_comparison")["definition"]["category"]
    assert definition["values"] == bound.describe("column_comparison")["definition"]["values"]
    assert source == before
