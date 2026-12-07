import copy
import json

import pytest
from pbip_test_support import published_tree

from spotultra.core import settings
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import writer
from spotultra.core.report.template import options as template_options
from spotultra.core.report.template import validation as template_validation
from spotultra.errors import SpecError


def _effect(index):
    return {"index": index, "type": "number", "positive": "#3377AA", "negative": None, "axis": None, "hide_text": False, "reverse": False}


def _library(project_dir, native, heatmap, bars):
    library = settings.report_template_in(catalog_records.report_template_dir(catalog_roots.catalog_root()))
    library = copy.deepcopy(library)
    alias = "custom_grid"
    library["visuals"][alias] = {"visual": native, "style": "grid", "roles": {"values": "Values"}}
    if native == "pivotTable":
        library["visuals"][alias]["roles"]["rows"] = "Rows"
    style = {
        "kind": "grid",
        "visual": alias,
        "palette": [],
        "objects": {"values": [{"properties": {"fontSize": 14, "fontFamily": "Georgia, serif"}}]},
        "container": {},
        "gradient": False,
        "heatmap": heatmap,
        "databars": [_effect(index) for index in (1, 2, 3)] if bars else [],
    }
    library["layout"]["slots"] = [{"role": "visual", "x": 24, "y": 80, "width": 900, "height": 320, "visual": style}]
    return library, alias


def _native(built, tmp):
    return next(
        visual
        for path in published_tree(built["folder"], tmp).glob("definition/pages/*/visuals/*/visual.json")
        if (visual := json.loads(path.read_text())["visual"])["visualType"] in ("tableEx", "pivotTable")
    )


@pytest.mark.parametrize("native", ["tableEx", "pivotTable"])
@pytest.mark.parametrize("heatmap", [False, True])
@pytest.mark.parametrize("bars", [False, True])
def test_supported_grid_effect_combinations_validate_and_emit_without_declared_option_allowlists(project_dir, tmp_path, native, heatmap, bars):
    library, alias = _library(project_dir, native, heatmap, bars)
    library["styles"]["databars"]["objects"]["columnFormatting"][0]["properties"]["dataBars"]["negativeColor"] = {"solid": "#AA2233"}
    assert template_validation.template_problems(library) == []
    model, _ = model_spec.load(project_dir / "model.yaml", rules=library["rules"])
    visual = {alias: "Current numeric fields", "values": ["Customer[Segment]", "Revenue", "Order[Amount]", "Orders", "Order[Shipped]"]}
    if native == "pivotTable":
        visual["rows"] = "Customer[Segment]"
    spec = {"name": "Effect report", "pages": [{"name": "Overview", "visuals": [visual]}]}
    original = copy.deepcopy((library, spec, model))
    emitted = _native(writer.write(spec, model, tmp_path, library, "powerbi://example/Test"), tmp_path)
    assert (library, spec, model) == original
    assert emitted["visualType"] == native
    projections = emitted["query"]["queryState"]["Values"]["projections"]
    expected = {projections[index]["queryRef"] for index in (1, 2, 3)}
    heats = [item for item in emitted["objects"]["values"] if "backColor" in item.get("properties", {}) and "FillRule" in json.dumps(item)]
    assert {item["selector"]["metadata"] for item in heats} == (expected if heatmap else set())
    for item in heats:
        assert item["selector"]["data"] == [{"dataViewWildcard": {"matchingOption": 1}}]
        assert item["properties"]["fontSize"]["expr"]["Literal"]["Value"] == "14D"
        assert item["properties"]["fontFamily"]["expr"]["Literal"]["Value"] == "'Georgia, serif'"
        driver = item["properties"]["backColor"]["solid"]["color"]["expr"]["FillRule"]["Input"]
        if item["selector"]["metadata"] == "Order.Amount":
            assert driver == {"SelectRef": {"ExpressionName": "Order.Amount"}}
        else:
            assert driver["Measure"]["Property"] in ("Revenue", "Orders")
    data_bars = [item for item in emitted["objects"].get("columnFormatting", []) if "dataBars" in item.get("properties", {})]
    assert {item["selector"]["metadata"] for item in data_bars} == (expected if bars else set())
    for item in data_bars:
        fills = item["properties"]["dataBars"]
        expected_colors = {"positiveColor": "#3377AA", "negativeColor": "#AA2233", "axisColor": library["theme"]["colors"]["databar_axis"]}
        assert {key: fills[key]["solid"]["color"]["expr"]["Literal"]["Value"] for key in expected_colors} == {
            key: f"'{value}'" for key, value in expected_colors.items()
        }


@pytest.mark.parametrize("native", ["tableEx", "pivotTable"])
def test_direct_report_heatmaps_use_supported_native_grid_capabilities(project_dir, tmp_path, native):
    library, alias = _library(project_dir, native, False, False)
    library["layout"]["slots"] = [{"role": "visual", "x": 24, "y": 80, "width": 900, "height": 320}]
    model, _ = model_spec.load(project_dir / "model.yaml", rules=library["rules"])
    visual = {alias: "Heat", "values": ["Customer[Segment]", "Revenue"], "heatmap": True}
    if native == "pivotTable":
        visual["rows"] = "Customer[Segment]"
    emitted = _native(
        writer.write({"name": "Direct report", "pages": [{"name": "Overview", "visuals": [visual]}]}, model, tmp_path, library, "powerbi://example/Test"),
        tmp_path,
    )
    heat = next(item for item in emitted["objects"]["values"] if item.get("selector", {}).get("metadata"))
    assert heat["selector"]["metadata"].endswith(".Revenue")


def test_heatmap_does_not_colour_text_or_date_fields_when_no_numeric_values_exist(project_dir, tmp_path):
    library, alias = _library(project_dir, "tableEx", True, False)
    assert template_validation.template_problems(library) == []
    model, _ = model_spec.load(project_dir / "model.yaml", rules=library["rules"])
    spec = {"name": "Non-numeric report", "pages": [{"name": "Overview", "visuals": [{alias: "Text", "values": ["Customer[Segment]", "Order[Shipped]"]}]}]}
    with pytest.raises(SpecError, match="heatmap needs a numeric value field"):
        writer.write(spec, model, tmp_path, library, "powerbi://example/Test")


@pytest.mark.parametrize("native", ["tableEx", "pivotTable"])
@pytest.mark.parametrize("declared", [None, [], ["databars"]])
def test_effective_native_grid_options_are_independent_of_template_declarations(native, declared):
    entry = {"visual": native, "style": "grid"}
    if declared is not None:
        entry["options"] = declared
    assert template_options.visual_options(entry) == {"heatmap", "databars"}


def test_explicit_custom_capabilities_are_preserved_without_assigning_native_grid_capabilities_to_unknown_types():
    assert template_options.visual_options({"visual": "customGrid", "style": "grid"}) == set()
    assert template_options.visual_options({"visual": "customGrid", "style": "grid", "options": ["heatmap"]}) == {"heatmap"}


@pytest.mark.parametrize(
    ("kind", "changes", "problem"),
    [
        ("line", {"gradient": True}, "requires a bar or column"),
        ("bar", {"heatmap": True}, "heatmap"),
        ("donut", {"databars": [_effect(0)]}, "databars"),
        ("pie", {"objects": {"labels": [{"properties": {"labelPosition": "Above"}}]}}, "Cartesian"),
        ("donut", {"objects": {"labels": [{"properties": {"labelPosition": "Under"}}]}}, "Cartesian"),
    ],
)
def test_shared_effect_contract_rejects_unsupported_formats_at_template_validation(kind, changes, problem):
    library = copy.deepcopy(catalog_packaged.shipped_report_template())
    style = {
        "visual": kind,
        "kind": library["visuals"][kind]["style"],
        "palette": [],
        "objects": {},
        "container": {},
        "gradient": False,
        "heatmap": False,
        "databars": [],
        **changes,
    }
    library["layout"]["slots"] = [{"role": "visual", "x": 24, "y": 80, "width": 900, "height": 320, "visual": style}]
    messages = template_validation.template_problems(library)
    assert any(problem in message for _, message in messages)
    assert any(problem in message for message in template_options.visual_effect_problems(style, library["visuals"]))


def test_direct_report_global_data_bars_bind_numeric_columns_without_requiring_a_measure(project_dir, tmp_path):
    library, alias = _library(project_dir, "tableEx", False, False)
    library["layout"]["slots"] = [{"role": "visual", "x": 24, "y": 80, "width": 900, "height": 320}]
    del library["styles"]["databars"]["objects"]["columnFormatting"][0]["properties"]["dataBars"]["axisColor"]
    model, _ = model_spec.load(project_dir / "model.yaml", rules=library["rules"])
    visual = {alias: "Numeric columns", "values": ["Customer[Segment]", "Order[Amount]", "Order[Id]", "Order[Shipped]"], "databars": True}
    emitted = _native(
        writer.write({"name": "Direct columns", "pages": [{"name": "Overview", "visuals": [visual]}]}, model, tmp_path, library, "powerbi://example/Test"),
        tmp_path,
    )
    bars = [item for item in emitted["objects"]["columnFormatting"] if "dataBars" in item.get("properties", {})]
    assert {item["selector"]["metadata"] for item in bars} == {"Order.Amount", "Order.Id"}
    assert all(item["properties"]["dataBars"]["axisColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'foreground'" for item in bars)


@pytest.mark.parametrize(("position", "accepted"), [("OutsideEnd", True), ("Under", False)])
def test_effect_validation_uses_the_same_resolved_theme_properties_as_rendering(position, accepted):
    library = copy.deepcopy(catalog_packaged.shipped_report_template())
    library["theme"]["name"] = position
    style = {
        "kind": "chart",
        "visual": "pie",
        "palette": [],
        "objects": {"labels": [{"properties": {"labelPosition": "{{name}}"}}]},
        "container": {},
        "gradient": False,
        "heatmap": False,
        "databars": [],
    }
    library["layout"]["slots"] = [{"role": "visual", "x": 24, "y": 80, "width": 900, "height": 320, "visual": style}]
    problems = template_validation.template_problems(library)
    if accepted:
        assert problems == []
    else:
        assert any("Cartesian" in message for _, message in problems)
