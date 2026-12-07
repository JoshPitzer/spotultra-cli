import copy
import json

import pytest
from pbip_test_support import published_tree

from spotultra.core import settings
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import slots, writer
from spotultra.errors import SpecError


def _entry(**properties):
    return [{"properties": properties}]


def _style(kind="chart", **effects):
    return {
        "kind": kind,
        "objects": {},
        "container": {
            "title": _entry(show=True, fontSize=18, bold=True, fontColor={"solid": "#171819"}),
            "subTitle": _entry(show=False),
            "background": _entry(show=True, color={"solid": "#FEFFFF"}, transparency=0),
            "border": _entry(show=False, radius=4),
            "dropShadow": _entry(show=False),
        },
        "gradient": False,
        "heatmap": False,
        "databars": [],
        **effects,
    }


def _slot(index, chosen):
    return {"role": "visual", "x": 24, "y": 80 + index * 240, "width": 600, "height": 220, "visual": chosen}


def _build(project_dir, tmp_path, chosen, content, palette_members=None):
    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
    settings.set_values(folder, {"layout": {"slots": [_slot(index, style) for index, style in enumerate(chosen)]}})
    template = settings.report_template_in(folder)
    before = copy.deepcopy(template)
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template["rules"])
    spec = {"name": "Shop Report", "pages": [{"name": "Overview", "visuals": content}]}
    original = copy.deepcopy(spec)
    built = writer.write(
        spec,
        model,
        tmp_path / "out",
        template,
        "powerbi://example/Test",
        "11111111-1111-1111-1111-111111111111",
        **({"palette_members": palette_members} if palette_members is not None else {}),
    )
    assert template == before and spec == original
    found = [json.loads(path.read_text()) for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]
    return [item["visual"] for item in sorted(found, key=lambda item: item["position"]["y"])]


def _properties(visual, section, group):
    return next(entry["properties"] for entry in visual[section][group] if not entry.get("selector"))


def _literal(properties, key):
    return properties[key]["expr"]["Literal"]["Value"]


def _colour(properties, key):
    return properties[key]["solid"]["color"]["expr"]["Literal"]["Value"]


def test_staged_chart_surface_and_typography_replace_defaults_without_replacing_report_content(project_dir, tmp_path):
    style = _style()
    style["objects"] = {
        "dataPoint": _entry(fillTransparency=0, borderShow=False),
        "categoryAxis": _entry(fontSize=12, labelColor={"solid": "#252627"}),
        "labels": _entry(show=False),
    }
    visual = _build(
        project_dir,
        tmp_path,
        [style],
        [{"bar": "Current business caption", "subtitle": "Generic preview subtitle", "category": "Customer[Segment]", "values": "Revenue"}],
    )[0]

    title = _properties(visual, "visualContainerObjects", "title")
    assert _literal(title, "text") == "'Current business caption'"
    assert _literal(title, "show") == "true"
    assert _literal(title, "fontSize") == "18D" and _literal(title, "bold") == "true"
    assert _colour(title, "fontColor") == "'#171819'"
    assert _literal(_properties(visual, "visualContainerObjects", "subTitle"), "show") == "false"
    assert _colour(_properties(visual, "visualContainerObjects", "background"), "color") == "'#FEFFFF'"
    border = _properties(visual, "visualContainerObjects", "border")
    assert _literal(border, "radius") == "4D" and _literal(border, "show") == "true"
    assert _literal(border, "width") == "0D" and _colour(border, "color") == "'#FEFFFF'"
    assert _literal(_properties(visual, "visualContainerObjects", "dropShadow"), "show") == "false"
    assert _literal(_properties(visual, "objects", "dataPoint"), "fillTransparency") == "0D"
    assert _literal(_properties(visual, "objects", "dataPoint"), "borderShow") == "false"
    assert _literal(_properties(visual, "objects", "labels"), "show") == "false"
    assert "FillRule" not in json.dumps(visual["objects"])
    assert visual["query"]["queryState"]["Y"]["projections"][0]["field"]["Measure"]["Property"] == "Revenue"
    assert all(len(entries) == len({json.dumps(entry.get("selector"), sort_keys=True) for entry in entries}) for entries in visual["objects"].values())


def test_a_reviewed_visible_panel_outline_keeps_its_own_stroke(project_dir, tmp_path):
    style = _style()
    style["container"]["border"] = _entry(show=True, radius=9, width=2, color={"solid": "#223344"})
    visual = _build(project_dir, tmp_path, [style], [{"bar": "Outlined", "category": "Customer[Segment]", "values": "Revenue"}])[0]
    border = _properties(visual, "visualContainerObjects", "border")
    assert _literal(border, "show") == "true" and _literal(border, "radius") == "9D"
    assert _literal(border, "width") == "2D" and _colour(border, "color") == "'#223344'"


def test_staged_absent_title_remains_hidden_after_report_caption_injection(project_dir, tmp_path):
    style = _style()
    style["container"]["title"] = _entry(show=False)
    visual = _build(project_dir, tmp_path, [style], [{"line": "Business title", "category": "Order[Id]", "values": "Revenue"}])[0]

    assert _literal(_properties(visual, "visualContainerObjects", "title"), "show") == "false"


@pytest.mark.parametrize(
    ("kind", "chosen", "native", "expected"),
    [
        ("bar", "InsideEnd", "labelPosition", "InsideEnd"),
        ("pie", "InsideCenter", "position", "inside"),
        ("donut", "OutsideEnd", "position", "outside"),
        ("pie", "Auto", "position", "preferOutside"),
    ],
)
def test_reviewed_placements_use_each_charts_native_label_and_legend_properties(project_dir, tmp_path, kind, chosen, native, expected):
    style = _style()
    style["objects"] = {"labels": _entry(show=True, labelPosition=chosen), "legend": _entry(show=True, position="Right")}
    visual = _build(project_dir, tmp_path, [style], [{kind: "Current caption", "category": "Customer[Segment]", "values": "Revenue"}])[0]

    labels = _properties(visual, "objects", "labels")
    assert _literal(labels, native) == f"'{expected}'"
    assert ("position" if native == "labelPosition" else "labelPosition") not in labels
    assert _literal(_properties(visual, "objects", "legend"), "position") == "'Right'"


def test_cartesian_label_placements_are_refused_on_pie_charts(project_dir, tmp_path):
    style = _style()
    style["objects"]["labels"] = _entry(show=True, labelPosition="Above")

    with pytest.raises(SpecError, match="needs a Cartesian chart"):
        _build(project_dir, tmp_path, [style], [{"pie": "Totals", "category": "Customer[Segment]", "values": "Revenue"}])


def test_staged_grid_keeps_its_header_and_values_and_suppresses_unobserved_conditional_formatting(project_dir, tmp_path):
    style = _style("grid")
    style["objects"] = {
        "columnHeaders": _entry(backColor={"solid": "#FFFFFF"}, fontColor={"solid": "#151617"}, fontSize=13, bold=True),
        "values": _entry(backColor={"solid": "#FFFFFF"}, fontColor={"solid": "#252627"}, fontSize=12),
        "grid": _entry(gridHorizontal=True, gridVertical=False, rowPadding=6),
    }
    visual = _build(
        project_dir,
        tmp_path,
        [style],
        [{"matrix": "Current totals", "rows": "Customer[Segment]", "values": "Revenue", "heatmap": True, "databars": True}],
    )[0]

    header, values, grid = (_properties(visual, "objects", group) for group in ("columnHeaders", "values", "grid"))
    assert _colour(header, "backColor") == "'#FFFFFF'" and _colour(header, "fontColor") == "'#151617'"
    assert _literal(header, "fontSize") == "13D" and _literal(values, "fontSize") == "12D"
    assert _literal(grid, "gridHorizontal") == "true" and _literal(grid, "gridVertical") == "false"
    assert "columnFormatting" not in visual["objects"]
    assert "FillRule" not in json.dumps(visual["objects"])
    assert visual["query"]["queryState"]["Values"]["projections"][0]["field"]["Measure"]["Property"] == "Revenue"


def test_reviewed_grid_effects_bind_the_current_reports_measure(project_dir, tmp_path):
    style = _style("grid", heatmap=True, databars=[_databar(0)])
    style["objects"]["values"] = _entry(fontSize=17, fontFamily="Georgia, serif")
    visual = _build(
        project_dir,
        tmp_path,
        [style],
        [{"matrix": "Order totals", "rows": "Customer[Segment]", "values": "Orders"}],
    )[0]

    heat = next(entry for entry in visual["objects"]["values"] if entry.get("selector", {}).get("metadata"))
    fill = heat["properties"]["backColor"]["solid"]["color"]["expr"]["FillRule"]
    assert fill["Input"]["Measure"]["Property"] == "Orders"
    assert _literal(heat["properties"], "fontSize") == "17D"
    assert _literal(heat["properties"], "fontFamily") == "'Georgia, serif'"
    bars = visual["objects"]["columnFormatting"]
    assert len(bars) == 1 and bars[0]["selector"]["metadata"].endswith(".Orders")


def _databar(index, **changes):
    return {"index": index, "type": "number", "positive": "#74C7FD", "negative": None, "axis": None, "hide_text": False, "reverse": False, **changes}


@pytest.mark.parametrize(("kind", "native"), [("column", "clusteredColumnChart"), ("bar", "clusteredBarChart")])
def test_report_chooses_the_chart_and_only_a_matching_chart_inherits_native_styling(project_dir, tmp_path, kind, native):
    style = _style(visual="column", objects={"categoryAxis": _entry(labelColor={"solid": "#A24B51"})})
    visual = _build(project_dir, tmp_path, [style], [{kind: "Current totals", "category": "Customer[Segment]", "values": "Revenue"}])[0]

    assert visual["visualType"] == native
    bindings = visual["query"]["queryState"]
    assert bindings["Category"]["projections"][0]["field"]["Column"]["Property"] == "Segment"
    assert bindings["Y"]["projections"][0]["field"]["Measure"]["Property"] == "Revenue"
    assert _colour(_properties(visual, "visualContainerObjects", "background"), "color") == "'#FEFFFF'"
    if kind == "column":
        assert _colour(_properties(visual, "objects", "categoryAxis"), "labelColor") == "'#A24B51'"
    else:
        assert "#A24B51" not in json.dumps(visual["objects"])


def test_each_panel_keeps_its_palette_and_binds_current_member_identities(project_dir, tmp_path):
    styles = [_style(visual="bar", palette=["#F8C120"]), _style(visual="donut", palette=["#A359BD", "#11B2CE"])]
    content = [
        {"bar": "Business volume", "category": "Customer[Segment]", "values": "Revenue"},
        {"donut": "Business mix", "category": "Customer[Segment]", "values": "Orders"},
    ]
    bar, donut = _build(project_dir, tmp_path, styles, content, {"Customer[Segment]": ["A", "B", "C"]})

    assert _colour(_properties(bar, "objects", "dataPoint"), "fill") == "'#F8C120'"
    assert _colour(_properties(donut, "objects", "dataPoint"), "fill") == "'#A359BD'"
    points = [item for item in donut["objects"]["dataPoint"] if item.get("selector")]
    assert [_colour(item["properties"], "fill") for item in points] == ["'#A359BD'", "'#11B2CE'", "'#A359BD'"]
    for item, value in zip(points, ("A", "B", "C"), strict=True):
        comparison = item["selector"]["data"][0]["scopeId"]["Comparison"]
        assert comparison["Left"]["Column"]["Property"] == "Segment"
        assert comparison["Right"]["Literal"]["Value"] == f"'{value}'"


def test_multicolour_panel_refuses_missing_actual_member_values(project_dir, tmp_path):
    with pytest.raises(SpecError, match="actual members"):
        _build(
            project_dir,
            tmp_path,
            [_style(visual="donut", palette=["#A359BD", "#11B2CE"])],
            [{"donut": "Mix", "category": "Customer[Segment]", "values": "Orders"}],
        )


def test_reviewed_value_gradient_uses_its_panel_endpoints_without_a_global_fill_override(project_dir, tmp_path):
    style = _style(visual="bar", palette=["#173A65", "#8CCBDD"], gradient=True)
    visual = _build(
        project_dir,
        tmp_path,
        [style],
        [{"bar": "Current totals", "category": "Customer[Segment]", "values": "Revenue", "labels": False}],
    )[0]

    points = visual["objects"]["dataPoint"]
    gradient = next(item["properties"]["fill"]["solid"]["color"]["expr"]["FillRule"] for item in points if item.get("selector"))
    rule = gradient["FillRule"]["linearGradient2"]
    assert rule["min"]["color"]["Literal"]["Value"] == "'#173A65'"
    assert rule["max"]["color"]["Literal"]["Value"] == "'#8CCBDD'"
    assert gradient["Input"]["Measure"]["Property"] == "Revenue"


def test_unrepresentable_reviewed_gradient_is_refused_instead_of_reusing_a_global_effect(project_dir, tmp_path):
    with pytest.raises(SpecError, match="reviewed value gradient"):
        _build(
            project_dir,
            tmp_path,
            [_style(visual="donut", palette=["#173A65"], gradient=True)],
            [{"donut": "Mix", "category": "Customer[Segment]", "values": "Revenue"}],
        )


def test_data_bars_apply_only_to_the_reviewed_numeric_column_with_its_saved_colours(project_dir, tmp_path):
    style = _style("grid", visual="table", databars=[_databar(1, negative="#AA2233", axis="#112233", hide_text=True, reverse=True)])
    visual = _build(
        project_dir,
        tmp_path,
        [style],
        [{"table": "Mixed values", "values": ["Customer[Segment]", "Revenue", "Orders"], "databars": True}],
    )[0]

    entries = [item for item in visual["objects"]["columnFormatting"] if item.get("selector")]
    assert len(entries) == 1 and entries[0]["selector"]["metadata"].endswith(".Revenue")
    bars = entries[0]["properties"]["dataBars"]
    assert _colour(bars, "positiveColor") == "'#74C7FD'"
    assert _colour(bars, "negativeColor") == "'#AA2233'"
    assert _colour(bars, "axisColor") == "'#112233'"
    assert _literal(bars, "hideText") == _literal(bars, "reverseDirection") == "true"


@pytest.mark.parametrize(("index", "message"), [(0, "requires a numeric field"), (3, "has 2 value fields")])
def test_data_bar_column_binding_refuses_missing_or_incompatible_fields(project_dir, tmp_path, index, message):
    with pytest.raises(SpecError, match=message):
        _build(project_dir, tmp_path, [_style("grid", databars=[_databar(index)])], [{"table": "Values", "values": ["Customer[Segment]", "Revenue"]}])


def test_reviewed_grid_outlines_override_theme_accent_rules_for_headers_body_and_totals(project_dir, tmp_path):
    style = _style("grid")
    style["objects"] = {
        "columnHeaders": _entry(outlineStyle=1, outlineColor={"solid": "#412BB7"}, outlineWeight=1),
        "values": _entry(outlineStyle=0),
        "total": _entry(outlineStyle=2, outlineColor={"solid": "#412BB7"}, outlineWeight=1),
    }
    visual = _build(project_dir, tmp_path, [style], [{"table": "Current values", "values": "Revenue"}])[0]

    for group in ("columnHeaders", "total"):
        assert _colour(_properties(visual, "objects", group), "outlineColor") == "'#412BB7'"
    assert _literal(_properties(visual, "objects", "values"), "outlineStyle") == "0D"


@pytest.mark.parametrize("shown", [False, True])
def test_grid_totals_use_each_native_visuals_visibility_and_typography_properties(project_dir, tmp_path, shown):
    style = _style("grid")
    style["objects"]["total"] = _entry(totals=shown, fontSize=15, bold=True)
    visuals = _build(
        project_dir,
        tmp_path,
        [style, style],
        [{"table": "Products", "values": "Revenue"}, {"matrix": "Regions", "rows": "Customer[Segment]", "values": "Revenue"}],
    )

    assert _literal(_properties(visuals[0], "objects", "total"), "totals") == str(shown).lower()
    subtotal = _properties(visuals[1], "objects", "subTotals")
    assert _literal(subtotal, "rowSubtotals") == _literal(subtotal, "columnSubtotals") == str(shown).lower()
    assert "totals" not in _properties(visuals[1], "objects", "total")
    for group in ("total", "rowTotal", "columnTotal"):
        assert _literal(_properties(visuals[1], "objects", group), "fontSize") == "15D"


@pytest.mark.parametrize(
    ("kind", "spec", "native", "value_role"),
    [
        ("chart", {"table": "Items", "values": "Revenue"}, "tableEx", "Values"),
        ("grid", {"bar": "Totals", "category": "Customer[Segment]", "values": "Revenue"}, "clusteredBarChart", "Y"),
        ("grid", {"text": "A text block"}, "textbox", None),
    ],
)
def test_report_content_in_another_slot_family_keeps_its_own_native_styling(project_dir, tmp_path, kind, spec, native, value_role):
    objects = {"categoryAxis": _entry(labelColor={"solid": "#A24B51"})} if kind == "chart" else {"columnHeaders": _entry(fontColor={"solid": "#A24B51"})}
    visual = _build(project_dir, tmp_path, [_style(kind, objects=objects)], [spec])[0]

    assert visual["visualType"] == native
    assert "#A24B51" not in json.dumps(visual["objects"])
    if value_role:
        assert visual["query"]["queryState"][value_role]["projections"][0]["field"]["Measure"]["Property"] == "Revenue"
        assert _colour(_properties(visual, "visualContainerObjects", "background"), "color") == "'#FEFFFF'"
    else:
        assert visual["objects"]["general"][0]["properties"]["paragraphs"][0]["textRuns"][0]["value"] == "A text block"
        assert "#FEFFFF" not in json.dumps(visual["visualContainerObjects"])


@pytest.mark.parametrize(
    ("style", "message"),
    [
        ({**_style(), "unexpected": True}, "visual.unexpected"),
        ({**_style(), "kind": "table"}, "kind"),
        ({**_style(), "gradient": "no"}, "gradient"),
        ({**_style(), "heatmap": 1}, "heatmap"),
        ({**_style(), "visual": "missing"}, "visual"),
        ({**_style(), "visual": "table"}, "family"),
        ({**_style(), "palette": ["bad"]}, "palette"),
        ({**_style(), "palette": "#123456"}, "palette"),
        ({**_style(), "databars": None}, "databars"),
        ({**_style(), "databars": True}, "databars"),
        ({**_style(), "databars": [_databar(-1)]}, "index"),
        ({**_style(), "databars": [_databar(True)]}, "index"),
        ({**_style(), "databars": [_databar(0), _databar(0)]}, "index"),
        ({**_style(), "databars": [_databar(0, type="text")]}, "type"),
        ({**_style(), "databars": [_databar(0, positive="bad")]}, "positive"),
        ({**_style(), "databars": [_databar(0, axis="bad")]}, "axis"),
        ({**_style(), "databars": [_databar(0, hide_text=1)]}, "hide_text"),
        ({**_style(), "objects": []}, "objects"),
        ({**_style(), "container": {"border": [{}]}}, "properties"),
        ({**_style(), "objects": {"labels": [{"properties": {}, "selector": []}]}}, "selector"),
        ({**_style(), "container": {"background": _entry(color={"solid": "{{colors.missing}}"})}}, "names no theme value"),
    ],
)
def test_invalid_visual_style_is_refused_without_catalog_writes(catalog_root, style, message):
    folder = catalog_records.report_template_dir(catalog_root)
    before = {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()}

    with pytest.raises(SpecError, match=message):
        settings.set_values(folder, {"layout": {"slots": [_slot(0, style)]}})

    assert {path.name: path.read_bytes() for path in folder.iterdir() if path.is_file()} == before


def test_visual_style_belongs_only_to_visual_slots(catalog_root):
    folder = catalog_records.report_template_dir(catalog_root)
    wrong = {**_slot(0, _style()), "role": "figure"}

    with pytest.raises(SpecError, match="belongs only to a visual slot"):
        settings.set_values(folder, {"layout": {"slots": [wrong]}})


def test_slot_reader_retains_the_reviewed_visual_payload():
    chosen = _style("grid")

    assert slots.read([_slot(0, chosen)])[0].visual == chosen
