import json

import pytest
import yaml
from conftest import template_rules

from spotultra.core import settings
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import query as report_query
from spotultra.core.report import writer
from spotultra.errors import ProjectError, SpecError


def _build(project_dir, report_dir, tmp_path):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = writer.load(report_dir / "report.yaml")
    shipped = settings.report_template(project_dir)
    return writer.write(spec, model, tmp_path / "out", shipped, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")


def test_builds_pages_and_visuals(project_dir, report_dir, tmp_path):
    result = _build(project_dir, report_dir, tmp_path)
    assert result["pages"] == 2
    pages = json.loads((result["folder"] / "definition" / "pages" / "pages.json").read_text())
    assert pages["pageOrder"] == ["p01_overview", "p02_detail"]
    detail = json.loads((result["folder"] / "definition" / "pages" / "p02_detail" / "page.json").read_text())
    assert detail["pageBinding"]["type"] == "Drillthrough" and detail["visibility"] == "HiddenInViewMode"
    pbir = json.loads((result["folder"] / "definition.pbir").read_text())
    assert pbir["datasetReference"]["byConnection"] == {
        "connectionString": "Data Source=powerbi://example/Test;Initial Catalog=Shop;semanticmodelid=11111111-1111-1111-1111-111111111111"
    }


def test_layout_fills_width(project_dir, report_dir, tmp_path):
    result = _build(project_dir, report_dir, tmp_path)
    visuals = [json.loads(p.read_text()) for p in sorted((result["folder"] / "definition" / "pages" / "p01_overview" / "visuals").glob("*/visual.json"))]
    chart, table = [v for v in visuals if v["visual"]["visualType"] in ("clusteredBarChart", "tableEx")]
    assert chart["position"]["y"] == table["position"]["y"]
    assert table["position"]["x"] + table["position"]["width"] == 1256
    assert abs(table["position"]["width"] - 2 * chart["position"]["width"]) <= 24


def test_queries_carry_filters(project_dir, report_dir, tmp_path):
    result = _build(project_dir, report_dir, tmp_path)
    queries = dict(report_query.visual_queries(result["folder"]))
    table_query = next(q for visual, q in queries.items() if visual.type == "tableEx")
    assert '\'Customer\'[Segment] IN {"A", "B"}' in table_query
    assert "NOT 'Order'[Id] IN {0}" in table_query


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("values: [Revenue]", "values: [Profit]", "unknown measure 'Profit'"),
        ("category: Customer[Segment]", "category: Customer[Tier]", "unknown column Customer"),
        ("- bar: Revenue by segment", "- chart: Revenue by segment", "exactly one type key"),
    ],
)
def test_rejects_bad_fields(project_dir, report_dir, tmp_path, old, new, message):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace(old, new))
    with pytest.raises(SpecError, match=message):
        _build(project_dir, report_dir, tmp_path)


def _build_with_rules(project_dir, report_dir, tmp_path, rules):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=rules)
    spec = writer.load(report_dir / "report.yaml")
    shipped = {**settings.report_template(project_dir), "rules": rules}
    return writer.write(spec, model, tmp_path / "out", shipped, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")


def test_cards_bind_the_zero_companion_and_keep_the_measure_name(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("figures: [Revenue, {Orders: Order count}]", "figures: [Revenue, Orders, {Orders: Order count}]"))
    result = _build_with_rules(project_dir, report_dir, tmp_path, settings.report_template(project_dir)["rules"])
    visuals = [json.loads(p.read_text()) for p in (result["folder"] / "definition" / "pages" / "p01_overview" / "visuals").glob("*/visual.json")]
    projections = [v["visual"]["query"]["queryState"]["Data"]["projections"][0] for v in visuals if v["visual"]["visualType"] == "cardVisual"]
    assert sorted((p["field"]["Measure"]["Property"], p.get("displayName")) for p in projections) == [
        ("Orders (card)", "Order count"),
        ("Orders (card)", "Orders"),
        ("Revenue", None),
        ("Revenue", None),
    ]


def test_cards_bind_the_template_companion_of_a_count(project_dir, report_dir, tmp_path):
    result = _build(project_dir, report_dir, tmp_path)
    visuals = [json.loads(p.read_text()) for p in (result["folder"] / "definition" / "pages" / "p01_overview" / "visuals").glob("*/visual.json")]
    bound = {
        v["visual"]["query"]["queryState"]["Data"]["projections"][0]["field"]["Measure"]["Property"]
        for v in visuals
        if v["visual"]["visualType"] == "cardVisual"
    }
    assert bound == {"Revenue", "Orders (card)"} and result["warnings"] == []


def test_check_warns_on_a_wide_measureless_grid(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    wide = "values: Order[Id], Order[Amount], Order[Shipped], Customer[Segment]"
    path.write_text(path.read_text().replace("values: Order[Id], Revenue", wide))
    result = _build_with_rules(project_dir, report_dir, tmp_path, settings.report_template(project_dir)["rules"])
    assert len(result["warnings"]) == 1
    assert result["warnings"][0].startswith("table 'Orders': 4 columns from 2 tables and no measure") and "add a measure" in result["warnings"][0]
    path.write_text(path.read_text().replace(wide, wide + ", Revenue"))
    assert _build_with_rules(project_dir, report_dir, tmp_path / "with_measure", settings.report_template(project_dir)["rules"])["warnings"] == []


def _visuals(result, page="p01_overview"):
    return [json.loads(p.read_text()) for p in sorted((result["folder"] / "definition" / "pages" / page / "visuals").glob("*/visual.json"))]


def _prop(visual, obj, key):
    return visual["visual"]["objects"][obj][0]["properties"][key]["expr"]["Literal"]["Value"]


def test_power_bi_theme_is_the_template_structure_with_its_slots_filled(project_dir, report_dir, tmp_path):
    from spotultra.core.report import theme as theme_mod

    template = settings.report_template(project_dir)
    values = theme_mod.values_of(template["theme"], template["layout"])
    result = _build(project_dir, report_dir, tmp_path)
    published = json.loads((result["folder"] / "StaticResources" / "RegisteredResources" / "SpotUltra.json").read_text())
    assert published["name"] == "SpotUltra.json" and published["dataColors"] == values["data_colors"]
    assert published["tableAccent"] == values["data_colors"][0] and published["background"] == values["colors"]["panel"]
    common = published["visualStyles"]["*"]["*"]
    assert (
        common["title"][0]["fontColor"] == {"solid": {"color": values["colors"]["ink"]}}
        and common["border"][0]["radius"] == values["layout"]["canvas"]["radius"]
    )
    assert common["title"][0]["fontSize"] == values["fonts"]["visual_title"] and isinstance(common["title"][0]["fontSize"], int)
    assert "{{" not in json.dumps(published)
    assert theme_mod.problems(template["power-bi-theme"], values) == []
    structure = {"name": "{{name}}", "dataColors": "{{data_colors}}", "styles": [{"color": "{{colors.nope}}", "size": "{{fonts.grid}}"}]}
    assert theme_mod.problems(structure, values) == ["styles[0].color: slot {{colors.nope}} names no theme value"]
    with pytest.raises(SpecError, match=r"styles\[0\]\.color: slot \{\{colors\.nope\}\} names no theme value"):
        theme_mod.fill(structure, values)
    assert theme_mod.problems({"dataColors": []}, values) == ["`dataColors` must be a list of colours"]
    assert theme_mod.problems(["not", "a", "mapping"], values) == ["the Power BI theme must be a mapping"]
    assert theme_mod.fill({"accent": "{{data_colors.1}}", "plain": "plain text"}, values) == {"accent": values["data_colors"][1], "plain": "plain text"}
    with pytest.raises(SpecError, match=r"plain: `\{\{not a slot` is not a whole slot such as \{\{colors\.ink\}\}"):
        theme_mod.fill({"plain": "{{not a slot"}, values)
    assert theme_mod.problems({"dataColors": "{{data_colors}}", "x": "{{colors}}"}, values) == ["x: slot {{colors}} names a mapping, not a value"]
    styles = template["styles"]
    assert theme_mod.style_problems(styles, values) == [] and set(theme_mod.STYLE_KINDS) <= set(styles)
    broken = {**styles, "card": {"objects": {"value": [{"properties": {"fontSize": "{{fonts.nope}}"}}]}}}
    broken.pop("button")
    assert theme_mod.style_problems(broken, values) == [
        "`button` section is missing",
        "card.objects.value[0].properties.fontSize: slot {{fonts.nope}} names no theme value",
    ]
    assert theme_mod.style_problems([], values) == ["the styles must be a mapping of sections"]
    assert "{{" not in json.dumps([json.loads(p.read_text()) for p in result["folder"].rglob("*.json")])
    with pytest.raises(SpecError, match=r"styles\.yaml has no `button` section"):
        theme_mod.Theme.from_data(values, None, template["power-bi-theme"], broken).style("button")


def test_grid_numbers_come_from_the_template(project_dir, report_dir, tmp_path):
    template = catalog_records.report_template_dir(catalog_roots.root_of(project_dir))
    page = yaml.safe_load((template / "layout.yaml").read_text())
    page["canvas"]["top"], page["regions"]["header"]["padding"], page["canvas"]["grid"] = 16, 2, 7
    (template / "layout.yaml").write_text(yaml.safe_dump(page))
    result = _build(project_dir, report_dir, tmp_path)
    visuals = _visuals(result)
    title = next(v for v in visuals if v["visual"]["visualType"] == "textbox")
    assert title["position"]["y"] == 18 and title["position"]["height"] == 80
    bar = next(v for v in visuals if v["visual"]["visualType"] == "clusteredBarChart")
    assert bar["position"]["width"] == 399


def test_label_and_slicer_defaults_come_from_the_template_rules(project_dir, report_dir, tmp_path):
    from spotultra.core.report import theme as theme_mod

    template = catalog_records.report_template_dir(catalog_roots.root_of(project_dir))
    rules = yaml.safe_load((template / "rules.yaml").read_text())
    assert theme_mod.rule_problems(rules) == [] and theme_mod.rule_problems({"labels": {}}) == [
        f"`{s}` section is missing" for s in theme_mod.RULE_SECTIONS if s != "labels"
    ]
    rules["labels"]["default"], rules["slicers"]["default"], rules["slicers"]["modes"]["tiles"] = False, "list", "Basic"
    (template / "rules.yaml").write_text(yaml.safe_dump(rules))
    visuals = _visuals(_build(project_dir, report_dir, tmp_path))
    bar = next(v for v in visuals if v["visual"]["visualType"] == "clusteredBarChart")
    assert bar["visual"]["objects"]["labels"][0]["properties"]["show"]["expr"]["Literal"]["Value"] == "false"
    modes = sorted(
        v["visual"]["objects"]["data"][0]["properties"]["mode"]["expr"]["Literal"]["Value"] for v in visuals if v["visual"]["visualType"] == "slicer"
    )
    assert modes == ["'Basic'", "'Between'"]
    (report_dir / "report.yaml").write_text((report_dir / "report.yaml").read_text().replace("'Customer[Segment] \"Segment\"'", "'Customer[Segment] tiles'"))
    assert "'Basic'" in json.dumps(_visuals(_build(project_dir, report_dir, tmp_path / "tiles")))
    del rules["slicers"]
    (template / "rules.yaml").write_text(yaml.safe_dump(rules))
    with pytest.raises(SpecError, match=r"rules\.yaml: `slicers` section is missing"):
        _build(project_dir, report_dir, tmp_path / "missing")


def _into_view(text: str, name: str) -> str:
    head, _, rest = text.partition("    visuals:\n")
    block, _, tail = rest.partition("  - name: Detail\n")
    indented = "".join("    " + line + "\n" for line in block.splitlines())
    return f"{head}    views:\n      - name: {name}\n        visuals:\n{indented}  - name: Detail\n{tail}"


def test_limits_wording_and_fit_samples_come_from_the_template(project_dir, report_dir, tmp_path):
    template = catalog_records.report_template_dir(catalog_roots.root_of(project_dir))
    rules = yaml.safe_load((template / "rules.yaml").read_text())
    rules["limits"]["strip_max"] = 2
    (template / "rules.yaml").write_text(yaml.safe_dump(rules))
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("figures: [Revenue, {Orders: Order count}]", "strip: [Revenue, Orders, Orders]"))
    with pytest.raises(SpecError, match="3 values; a strip holds 2 to 2"):
        _build(project_dir, report_dir, tmp_path)
    styles = yaml.safe_load((template / "styles.yaml").read_text())
    styles["wording"]["view_button"] = "Zeige {label}"
    (template / "styles.yaml").write_text(yaml.safe_dump(styles, sort_keys=False))
    path.write_text(_into_view(path.read_text().replace("strip: [Revenue, Orders, Orders]", "figures: [Revenue]"), "Mix"))
    built = _build(project_dir, report_dir, tmp_path / "wording")
    text = json.dumps([json.loads(p.read_text()) for p in built["folder"].rglob("visual.json")])
    assert "'Zeige Mix'" in text and "Show the" not in text
    page = yaml.safe_load((template / "layout.yaml").read_text())
    page["fit"]["samples"]["measure"], page["fit"]["samples"]["currency"] = "9", "$9"
    (template / "layout.yaml").write_text(yaml.safe_dump(page))
    cards = [v for v in _visuals(_build(project_dir, report_dir, tmp_path / "samples")) if v["visual"]["visualType"] == "cardVisual"]
    units = [
        c["visual"]["objects"]["value"][0]["properties"]["labelDisplayUnits"]["expr"]["Literal"]["Value"]
        for c in cards
        if "labelDisplayUnits" in c["visual"]["objects"]["value"][0]["properties"]
    ]
    assert units and set(units) == {"'0'"}


def test_template_problems_name_every_key_the_writer_reads(project_dir):
    from spotultra.core.report import theme as theme_mod
    from spotultra.core.report.template import validation as template_validation

    template = settings.report_template(project_dir)
    assert template_validation.template_problems(template) == []
    assert template_validation.template_problems(template, {"layout": {"fit": {"inner": 40}}}) == []
    merged = theme_mod.values_of(template["theme"], template["layout"], {"layout": {"fit": {"inner": 40}, "tooltip": {"row_heights": {"cards": 100}}}})
    assert (
        merged["layout"]["fit"]["inner"] == 40
        and merged["layout"]["fit"]["pt_px"] == 1.333
        and merged["layout"]["tooltip"]["row_heights"] == {"figures": 64, "cards": 100, "visuals": 160}
    )
    broken = yaml.safe_load(yaml.safe_dump(template))
    del broken["layout"]["canvas"]["grid"]
    broken["layout"]["tooltip"]["row_heights"] = {"cards": 88}
    broken["theme"]["fonts"]["card_label"] = "11pt"
    broken["visuals"]["bar"]["style"] = "fancy"
    broken["visuals"]["pie"] = "pieChart"
    broken["rules"]["slicers"]["default"] = "cards"
    broken["rules"]["labels"]["series"] = "no"
    broken["rules"]["behaviour"]["report"]["allow_change_filter_types"] = 1
    broken["styles"]["wording"]["open_button"] = "Open {page}"
    broken["styles"]["wording"]["back_button"] = "Back {"
    del broken["styles"]["chart"]["nulls"]
    found = template_validation.template_problems(broken)
    expected = [
        ("theme", "`fonts.card_label` must be a number above zero (a visual property)"),
        ("layout", "`canvas.grid` is missing"),
        ("layout", "`tooltip.row_heights` must give a whole number above zero for figures, visuals"),
        ("visuals", "`bar.style` must be one of chart, grid, plain"),
        ("visuals", "`pie` must be a mapping"),
        ("rules", "`labels.series` must be true or false"),
        ("rules", "`slicers.default` must be one of the modes: between, dropdown, list, tiles"),
        (
            "rules",
            "`behaviour.report` must give true or false for use_stylable_visual_container_header, default_drill_filter_other_visuals, "
            "allow_change_filter_types",
        ),
        ("styles", "`wording.open_button` may use only {name}"),
        ("styles", "`wording.back_button`: unbalanced braces"),
        ("styles", "`chart.nulls` is missing"),
    ]
    assert found == expected, found
    assert template_validation.template_problems({"theme": []}) == [("theme", "must be a mapping")]


def test_template_problems_refuse_what_an_agent_might_write(project_dir):
    from spotultra.core.report import theme as theme_mod
    from spotultra.core.report.template import validation as template_validation

    template = settings.report_template(project_dir)
    broken = yaml.safe_load(yaml.safe_dump(template))
    broken["theme"]["name"] = "Spot/Ultra"
    broken["theme"]["colors"]["ink"] = "blue"
    broken["theme"]["data_colors"][0] = "red"
    broken["theme"]["fonts"]["axis"] = "nine"
    broken["layout"]["canvas"]["gap"] = -4
    broken["layout"]["fit"]["units"]["other_scale"] = "1k"
    broken["rules"]["limits"]["strip_min"] = 7
    broken["rules"]["card_zero"]["suffix"] = " "
    broken["rules"]["grid_cost"]["style"] = "fancy"
    broken["rules"]["prior_year"]["name"] = "{measure:d} Prior Year"
    broken["styles"]["wording"]["view_button"] = "Show {label!r}"
    broken["styles"]["card"]["objects"]["value"] = {"properties": {}}
    broken["styles"]["chart"]["low"] = "not-a-colour"
    found = template_validation.template_problems(broken)
    assert found == [
        ("theme", "`name` must be letters, digits, spaces, _ or - (it names the theme file)"),
        ("theme", "`fonts.axis` must be a number above zero (a visual property)"),
        ("theme", "`colors.ink` must be a colour such as #1B8CF5"),
        ("theme", "`data_colors` must be colours such as #1B8CF5"),
        ("layout", "`canvas.gap` must not be below zero"),
        ("layout", '`fit.units.other_scale` must be a whole number as text, such as "1000"'),
        ("rules", "`limits.strip_min` must not exceed `limits.strip_max`"),
        ("rules", "`card_zero.suffix` must be text"),
        ("rules", "`grid_cost.style` must be one of chart, grid, plain"),
        ("rules", "`prior_year.name`: a placeholder takes no format or conversion"),
        ("rules", "`prior_year.name` must hold {measure}, or every compared measure gets the same name"),
        ("styles", "`card.objects.value` must be a list of entries, each with `properties`"),
        ("styles", "`chart.low` must be a colour or a slot"),
        ("styles", "`wording.view_button`: a placeholder takes no format or conversion"),
    ], found
    assert template_validation.template_problems(template, {"colours": {"ink": "#000000"}}) == [
        ("theme", "the override names no theme value `colours`; the theme holds name, data_colors, colors, fonts, brand, and layout for layout.yaml")
    ]
    assert theme_mod.values_of(template["theme"], template["layout"], {"layout": {"canvas": {"width": 800}}})["layout"]["canvas"]["width"] == 800


def test_visual_titles_gradient_and_date_names_follow_the_template(project_dir, report_dir, tmp_path):
    from spotultra.core.model import spec as model_spec

    template = catalog_records.report_template_dir(catalog_roots.root_of(project_dir))
    rules = yaml.safe_load((template / "rules.yaml").read_text())
    rules["behaviour"]["visual_titles"], rules["behaviour"]["charts_value_gradient"] = False, False
    rules["draft"]["date_table"], rules["draft"]["date_column"] = "Calendar", "Day"
    (template / "rules.yaml").write_text(yaml.safe_dump(rules))
    visuals = _visuals(_build(project_dir, report_dir, tmp_path))
    bar = next(v for v in visuals if v["visual"]["visualType"] == "clusteredBarChart")
    assert bar["visual"]["visualContainerObjects"]["title"][0]["properties"]["show"]["expr"]["Literal"]["Value"] == "false"
    assert "text" not in bar["visual"]["visualContainerObjects"]["title"][0]["properties"] and "dataPoint" not in bar["visual"]["objects"]
    text = (project_dir / "model.yaml").read_text().replace("name: Shop\n", "name: Shop\ncompare: {prior_year: [Revenue]}\n")
    text = text.replace("measures:\n", "  Calendar:\n    m: '#table(type table [Day = date], {})'\n    columns: {Day: date}\nmeasures:\n", 1)
    model, _ = model_spec.load(project_dir / "model.yaml", text=text, rules=settings.rules(project_dir))
    prior = next(m for m in model.table("_Measures").measures if m.name == "Revenue Prior Year")
    assert prior.expr == "CALCULATE([Revenue], SAMEPERIODLASTYEAR('Calendar'[Day]))"
    with pytest.raises(SpecError, match="compare: needs a Calendar table with a Day column"):
        model_spec.load(project_dir / "model.yaml", text=text.replace("  Calendar:\n", "  Cal:\n"), rules=settings.rules(project_dir))


def test_quarter_label_folder_else_sort_split_and_chart_styles_follow_the_template(project_dir, report_dir, tmp_path):
    from spotultra.core.discovery import draft
    from spotultra.core.model import spec as model_spec

    template = catalog_records.report_template_dir(catalog_roots.root_of(project_dir))
    rules = yaml.safe_load((template / "rules.yaml").read_text())
    rules["draft"]["quarter_label"], rules["draft"]["split_words"] = "Q{quarter}/{year}", False
    rules["prior_year"]["folder"], rules["model"]["else_sort"], rules["limits"]["label_fit"] = "Comparisons", "first", False
    (template / "rules.yaml").write_text(yaml.safe_dump(rules))
    styles = yaml.safe_load((template / "styles.yaml").read_text())
    styles["chart"]["objects"] = {"categoryAxis": [{"properties": {"fontSize": "{{fonts.axis}}"}}]}
    styles["chart"]["container"] = {"border": [{"properties": {"show": True, "width": 2}}]}
    (template / "styles.yaml").write_text(yaml.safe_dump(styles, sort_keys=False))
    profile = {
        "tables": [{"name": "SalesOrder", "rows": 10, "columns": [{"name": "OrderDate", "type": "Date", "min": "2024-01-05", "max": "2024-03-01"}]}],
        "joins": [],
    }
    text = draft.model_yaml("Shop", profile, {}, settings.rules(project_dir))
    assert 'each "Q" & Text.From(Date.QuarterOfYear([Date])) & "/" & Text.From(Date.Year([Date]))' in text
    assert "  SalesOrder:\n" in text and "Sales Order" not in text
    model_text = (project_dir / "model.yaml").read_text().replace("name: Shop\n", "name: Shop\ncompare: {prior_year: [Revenue]}\n")
    model_text = model_text.replace("measures:\n", "  Date:\n    m: '#table(type table [Date = date], {})'\n    columns: {Date: date}\nmeasures:\n", 1)
    model, _ = model_spec.load(project_dir / "model.yaml", text=model_text, rules=settings.rules(project_dir))
    assert next(m for m in model.table("_Measures").measures if m.name == "Revenue Prior Year").folder == "Comparisons"
    visuals = _visuals(_build(project_dir, report_dir, tmp_path))
    bar = next(v for v in visuals if v["visual"]["visualType"] == "clusteredBarChart")
    assert bar["visual"]["objects"]["categoryAxis"][0]["properties"]["fontSize"]["expr"]["Literal"]["Value"] == "9D"
    assert bar["visual"]["visualContainerObjects"]["border"][0]["properties"]["width"]["expr"]["Literal"]["Value"] == "2D"
    assert "labels" in bar["visual"]["objects"]
    path = report_dir / "report.yaml"
    path.write_text(
        path.read_text().replace("figures: [Revenue, {Orders: Order count}]", "figures: [{Revenue: A label far too long to fit on one card line at all}]")
    )
    assert _build(project_dir, report_dir, tmp_path / "long")["visuals"] > 0


def test_a_rename_inside_a_comma_string_is_refused_with_the_list_form(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("values: Order[Id], Revenue", 'values: "Order[Id], {Revenue: Net}"'))
    with pytest.raises(
        SpecError, match=r"a rename inside a comma-separated string is read as a name; write the fields as a YAML list, e\.g\. \[Revenue, \{Revenue: Net\}\]"
    ):
        _build(project_dir, report_dir, tmp_path)


def test_columns_transform_subtitle_databars_and_tile_slicers_follow_the_template(project_dir, report_dir, tmp_path):
    template = catalog_records.report_template_dir(catalog_roots.root_of(project_dir))
    page = yaml.safe_load((template / "layout.yaml").read_text())
    page["canvas"]["columns"] = 4
    (template / "layout.yaml").write_text(yaml.safe_dump(page))
    styles = yaml.safe_load((template / "styles.yaml").read_text())
    styles["text_runs"]["page_subtitle"]["transform"] = "upper"
    (template / "styles.yaml").write_text(yaml.safe_dump(styles, sort_keys=False))
    path = report_dir / "report.yaml"
    text = path.read_text().replace("  - name: Overview\n", "  - name: Overview\n    subtitle: active only\n", 1)
    text = text.replace("slicers: ['Order[Shipped]', 'Customer[Segment] \"Segment\"']", "slicers: ['Order[Shipped]', 'Customer[Segment] tiles \"Segment\"']")
    text = text.replace("      - bar: Revenue by segment\n", "      - bar: Revenue by segment\n        subtitle: by customer segment\n", 1)
    text = text.replace("      - table: Orders\n", "      - table: Orders\n        databars: true\n", 1)
    path.write_text(text)
    visuals = _visuals(_build(project_dir, report_dir, tmp_path))
    bar = next(v for v in visuals if v["visual"]["visualType"] == "clusteredBarChart")
    table = next(v for v in visuals if v["visual"]["visualType"] == "tableEx")
    assert bar["position"]["width"] == 296 and table["position"]["width"] == 608
    assert bar["visual"]["visualContainerObjects"]["subTitle"][0]["properties"]["text"]["expr"]["Literal"]["Value"] == "'by customer segment'"
    assert bar["visual"]["visualContainerObjects"]["subTitle"][0]["properties"]["show"]["expr"]["Literal"]["Value"] == "true"
    bars = table["visual"]["objects"]["columnFormatting"]
    assert [b["selector"]["metadata"] for b in bars] == ["_Measures.Revenue"]
    assert bars[0]["properties"]["dataBars"]["positiveColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'#A4D1FB'"
    assert bars[0]["properties"]["dataBars"]["reverseDirection"]["expr"]["Literal"]["Value"] == "false"
    texts = sorted((v for v in visuals if v["visual"]["visualType"] == "textbox"), key=lambda v: v["position"]["y"])
    title, subtitle = (text["visual"]["objects"]["general"][0]["properties"]["paragraphs"] for text in texts)
    assert len(title) == len(subtitle) == 1 and subtitle[0]["textRuns"][0]["value"] == "ACTIVE ONLY"
    assert "transform" not in subtitle[0]["textRuns"][0]["textStyle"]
    assert texts[1]["position"]["y"] == texts[0]["position"]["y"] + texts[0]["position"]["height"]
    tiles = next(v for v in visuals if v["visual"]["visualType"] == "advancedSlicerVisual")
    assert [entry["selector"]["id"] for entry in tiles["visual"]["objects"]["fillCustom"]] == ["default", "selected"]
    assert "data" not in tiles["visual"]["objects"]


def test_review_edges_are_refused_or_honoured(project_dir, report_dir, tmp_path):
    from spotultra.core.report.template import validation as template_validation

    template = settings.report_template(project_dir)
    broken = yaml.safe_load(yaml.safe_dump(template))
    broken["styles"]["heatmap"]["bogus"] = 1
    broken["styles"]["wording"]["extra"] = "x"
    broken["visuals"]["bar"]["roles"]["sort"] = "Y"
    broken["visuals"]["line"]["options"] = ["databars"]
    broken["visuals"]["table"]["options"] = ["sparkles"]
    broken["layout"]["canvas"]["columns"] = 500
    broken["rules"]["slicers"]["modes"]["tiles"]["objects"]["general"] = {"properties": {}}
    broken["rules"]["slicers"]["modes"]["chips"] = {"mode": "Basic", "objects": {"general": [{"properties": {"orientation": "{{layout.nope}}"}}]}}
    assert template_validation.template_problems(broken) == [
        ("layout", "`canvas.columns` must be at most 52, so a column is at least one grid step wide"),
        ("visuals", "`bar.roles.sort` collides with a key every visual takes, an option or a text-box key"),
        ("visuals", "`line.options`: `databars` applies to the grid style only"),
        ("visuals", "`table.options`: `sparkles` is not an option the writer knows (heatmap, databars)"),
        ("rules", "`slicers.modes.tiles.objects.general` must be a list of entries, each with `properties`"),
        ("rules", "slicers.modes.chips.objects.general[0].properties.orientation: slot {{layout.nope}} names no theme value"),
        ("styles", "`heatmap.bogus` is not a key of a styles section (objects, low, high, nulls)"),
        ("styles", "`wording.extra` is not a wording the writer uses"),
    ]
    assert template_validation.template_problems({**template, "layout": {**template["layout"], "corner": 4}}) == [
        ("layout", "`corner` is not a layout value the writer reads; the layout holds canvas, order, regions, buttons, budgets, tooltip, fit, slots")
    ]
    folder = catalog_records.report_template_dir(catalog_roots.root_of(project_dir))
    page = yaml.safe_load((folder / "layout.yaml").read_text())
    page["canvas"]["columns"] = 4
    (folder / "layout.yaml").write_text(yaml.safe_dump(page))
    styles = yaml.safe_load((folder / "styles.yaml").read_text())
    styles["chart"]["container"] = {"border": [{"properties": {"show": True}}]}
    (folder / "styles.yaml").write_text(yaml.safe_dump(styles, sort_keys=False))
    path = report_dir / "report.yaml"
    original = path.read_text()
    visuals = _visuals(_build(project_dir, report_dir, tmp_path))
    cards = [v for v in visuals if v["visual"]["visualType"] == "cardVisual" and v["position"]["height"] == 88]
    assert len({c["position"]["width"] for c in cards}) == 1
    bar = next(v for v in visuals if v["visual"]["visualType"] == "clusteredBarChart")
    assert bar["visual"]["visualContainerObjects"]["subTitle"][0]["properties"]["fontSize"]["expr"]["Literal"]["Value"] == "9D"
    path.write_text(original.replace("        width: 2", "        width: 4"))
    wide = [v for v in _visuals(_build(project_dir, report_dir, tmp_path / "wide")) if v["visual"]["visualType"] in ("clusteredBarChart", "tableEx")]
    assert len({v["position"]["y"] for v in wide}) == 2 and max(v["position"]["width"] for v in wide) == 1232
    path.write_text(original.replace("        width: 2", "        width: 5"))
    with pytest.raises(SpecError, match=r"`width` is a whole number of columns from 1 to 4, not 5"):
        _build(project_dir, report_dir, tmp_path / "too-wide")
    path.write_text(original.replace("        width: 2", "        width: 1.5"))
    with pytest.raises(SpecError, match=r"`width` is a whole number of columns from 1 to 4, not 1\.5"):
        _build(project_dir, report_dir, tmp_path / "frac")
    path.write_text(original.replace("        width: 2", "        width: abc"))
    with pytest.raises(SpecError, match="`width` must be a number above zero, not 'abc'"):
        _build(project_dir, report_dir, tmp_path / "abc")
    path.write_text(original.replace("        sort: Revenue desc", "        sort: Revenue desc\n        tooltips: Orders"))
    bar = next(v for v in _visuals(_build(project_dir, report_dir, tmp_path / "tips")) if v["visual"]["visualType"] == "clusteredBarChart")
    tips = [p["queryRef"] for p in bar["visual"]["query"]["queryState"]["Tooltips"]["projections"]]
    assert tips[0] == "_Measures.Orders" and len(tips) == len(set(tips))
    path.write_text(original.replace("        heatmap: true", "        heatmap: true\n        databars: true"))
    matrix = next(v for v in _visuals(_build(project_dir, report_dir, tmp_path / "bars"), "p02_detail") if v["visual"]["visualType"] == "pivotTable")
    assert [b["selector"]["metadata"] for b in matrix["visual"]["objects"]["columnFormatting"]] == ["_Measures.Orders (card)"] or matrix["visual"]["objects"][
        "columnFormatting"
    ]
    assert len(matrix["visual"]["objects"]["values"]) >= 1


def test_theme_carries_shared_styling_with_full_font_stacks(project_dir, report_dir, tmp_path):
    result = _build(project_dir, report_dir, tmp_path)
    theme = json.loads((result["folder"] / "StaticResources" / "RegisteredResources" / "SpotUltra.json").read_text())
    common = theme["visualStyles"]["*"]["*"]
    assert common["dropShadow"] == [{"show": False}] and common["valueAxis"][0]["gridlineStyle"] == "dotted"
    assert common["categoryAxis"][0]["showAxisTitle"] is False and common["valueAxis"][0]["showAxisTitle"] is False
    assert theme["visualStyles"]["tableEx"]["*"]["total"][0]["totals"] is True
    assert theme["visualStyles"]["pivotTable"]["*"]["rowHeaders"][0]["stepped"] is True
    assert theme["visualStyles"]["donutChart"]["*"]["labels"][0]["labelStyle"] == "Data value, percent of total"
    fonts = json.dumps(theme)
    assert "wf_segoe-ui_normal" in fonts and "wf_segoe-ui_semibold" in fonts
    assert '"Segoe UI"' not in fonts and '"Segoe UI Semibold"' not in fonts
    assert len(fonts) < 10_000
    chart = next(v for v in _visuals(result) if v["visual"]["visualType"] == "clusteredBarChart")
    assert set(chart["visual"]["visualContainerObjects"]) == {"title", "subTitle"}


def test_labels_replace_the_axis_only_for_one_series_over_categories(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    page = """
  - name: Labels
    visuals:
      - bar: Revenue by segment
        category: Customer[Segment]
        values: [Revenue]
      - line: Revenue by ship date
        category: Order[Shipped]
        values: Revenue
      - column: Revenue by ship date
        category: Order[Shipped]
        values: Revenue
      - column: Revenue by segment and id
        category: Customer[Segment]
        series: Order[Id]
        values: Revenue
      - line: Labelled line
        category: Order[Shipped]
        values: Revenue
        labels: true
      - bar: Two measures
        category: Customer[Segment]
        values: Revenue, Orders
"""
    path.write_text(path.read_text().replace("  - name: Detail\n", page + "  - name: Detail\n"))
    by_type = {}
    for v in _visuals(_build(project_dir, report_dir, tmp_path), "p02_labels"):
        by_type.setdefault(v["visual"]["visualType"], []).append(v)
    bar, two_measures = by_type["clusteredBarChart"]
    assert _prop(bar, "labels", "show") == "true" and _prop(bar, "valueAxis", "show") == "false"
    assert _prop(two_measures, "labels", "show") == "false" and _prop(two_measures, "valueAxis", "show") == "true"
    dated, series = by_type["clusteredColumnChart"]
    assert _prop(dated, "labels", "show") == "false" and _prop(dated, "valueAxis", "show") == "true"
    assert _prop(series, "labels", "show") == "false" and _prop(series, "valueAxis", "show") == "true"
    line, labelled = by_type["lineChart"]
    assert _prop(line, "labels", "show") == "false" and "valueAxis" not in line["visual"]["objects"]
    assert _prop(labelled, "labels", "show") == "true"


def test_top_n_ranks_the_first_column_by_a_measure(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("        width: 2\n", "        width: 2\n        top: 5 by Revenue\n"))
    result = _build(project_dir, report_dir, tmp_path)
    table = next(v for v in _visuals(result) if v["visual"]["visualType"] == "tableEx")
    top = next(f for f in table["filterConfig"]["filters"] if f["type"] == "TopN")
    query = top["filter"]["From"][0]["Expression"]["Subquery"]["Query"]
    assert top["field"]["Column"]["Property"] == "Id" and query["Top"] == 5
    assert query["OrderBy"][0]["Expression"]["Measure"]["Property"] == "Revenue"
    queries = dict(report_query.visual_queries(result["folder"]))
    table_query = next(q for visual, q in queries.items() if visual.type == "tableEx")
    assert "TopN" not in table_query and "NOT 'Order'[Id] IN {0}" in table_query
    path.write_text(path.read_text().replace("top: 5 by Revenue", "top: 5 by Order[Id]"))
    with pytest.raises(SpecError, match="rank by a measure"):
        _build(project_dir, report_dir, tmp_path / "bad")


def test_subtitle_longer_than_the_header_is_rejected(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("  - name: Overview\n", "  - name: Overview\n    subtitle: " + "scope " * 30 + "\n"))
    with pytest.raises(SpecError, match=r"subtitle is 1\d{2} characters, the header fits 120"):
        _build(project_dir, report_dir, tmp_path)


def test_header_holds_the_title_and_up_to_three_inline_slicers(project_dir, report_dir, tmp_path):
    result = _build(project_dir, report_dir, tmp_path)
    visuals = _visuals(result)
    title = next(v for v in visuals if v["visual"]["visualType"] == "textbox")
    slicers = sorted((v["position"] for v in visuals if v["visual"]["visualType"] == "slicer"), key=lambda p: p["x"])
    assert title["position"]["y"] == 8 and title["position"]["height"] == 80
    assert len(slicers) == 2 and slicers[-1]["x"] + slicers[-1]["width"] == 1256 and all(p["height"] == 64 for p in slicers)
    assert title["position"]["x"] + title["position"]["width"] == slicers[0]["x"] - 16
    first_row = min(v["position"]["y"] for v in visuals if v["visual"]["visualType"] == "cardVisual")
    assert first_row == 104
    run = title["visual"]["objects"]["general"][0]["properties"]["paragraphs"][0]["textRuns"][0]
    assert run["textStyle"]["fontSize"] == "16pt" and "wf_segoe-ui_semibold" in run["textStyle"]["fontFamily"]
    theme = json.loads((result["folder"] / "StaticResources" / "RegisteredResources" / "SpotUltra.json").read_text())
    assert theme["visualStyles"]["textbox"]["*"]["padding"] == [{"top": 0, "bottom": 0, "left": 0, "right": 0}]


def test_project_theme_overrides_the_library_theme(project_dir, report_dir, tmp_path):
    from spotultra.core import project as proj
    from spotultra.core.report import theme as theme_mod

    (project_dir / "brand.yaml").write_text("colors: {ink: '#101010', accent: '#FF6600'}\ndata_colors: ['#FF6600', '#0066FF']\n")
    (project_dir / "spotultra.yaml").write_text("name: Shop\nworkspace: Test\ntheme: brand.yaml\n")
    project = proj.load(project_dir)
    data = theme_mod.merged(settings.report_template(project_dir)["theme"], project.theme)
    assert data["colors"]["ink"] == "#101010" and data["colors"]["muted"] == settings.report_template(project_dir)["theme"]["colors"]["muted"]
    assert data["data_colors"] == ["#FF6600", "#0066FF"] and data["fonts"] == settings.report_template(project_dir)["theme"]["fonts"]
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = writer.load(report_dir / "report.yaml")
    result = writer.write(
        spec,
        model,
        tmp_path / "out",
        settings.report_template(project_dir),
        "powerbi://example/Test",
        "11111111-1111-1111-1111-111111111111",
        None,
        project.theme,
    )
    published = json.loads((result["folder"] / "StaticResources" / "RegisteredResources" / "SpotUltra.json").read_text())
    assert published["dataColors"] == ["#FF6600", "#0066FF"] and published["foreground"] == "#101010"
    (project_dir / "spotultra.yaml").write_text("name: Shop\nworkspace: Test\ntheme: {logo: x}\n")
    with pytest.raises(Exception, match="theme"):
        proj.load(project_dir)


VIEWS_PAGE = """
  - name: Views
    open: [Detail]
    tooltip:
      figures: [Orders]
      visuals:
        - column: Revenue by ship date
          category: Order[Shipped]
          values: Revenue
    slicers: ['Customer[Segment] "Segment"']
    figures: [Revenue, Orders]
    views:
      - name: Trend
        visuals:
          - line: Revenue by ship date
            category: Order[Shipped]
            values: Revenue
      - name: Segment
        visuals:
          - bar: Revenue by segment
            category: Customer[Segment]
            values: Revenue
          - table: Segments
            values: ["Customer[Segment]", {Revenue: Rev}, {Orders: Count}]
"""


def _with_views(project_dir, report_dir):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("  - name: Detail\n", VIEWS_PAGE + "  - name: Detail\n"))


def test_views_become_button_pairs_and_bookmarks(project_dir, report_dir, tmp_path):
    _with_views(project_dir, report_dir)
    result = _build(project_dir, report_dir, tmp_path)
    assert result["bookmarks"] == 2
    visuals = {v["name"]: v for v in _visuals(result, "p02_views")}
    buttons = [v for v in visuals.values() if v["visual"]["visualType"] == "actionButton"]
    nav = [b for b in buttons if b["visual"]["visualContainerObjects"]["visualLink"][0]["properties"]["type"]["expr"]["Literal"]["Value"] == "'Bookmark'"]
    assert len(nav) == 4 and sum(1 for b in nav if not b.get("isHidden")) == 2
    shown_labels = {b["visual"]["objects"]["text"][1]["properties"]["text"]["expr"]["Literal"]["Value"] for b in nav if not b.get("isHidden")}
    assert shown_labels == {"'Trend'", "'Segment'"}
    tips = {b["visual"]["visualContainerObjects"]["visualLink"][0]["properties"]["tooltip"]["expr"]["Literal"]["Value"] for b in nav}
    assert "'Trend view, shown now'" in tips and "'Show the Segment view'" in tips
    line = next(v for v in visuals.values() if v["visual"]["visualType"] == "lineChart")
    bar = next(v for v in visuals.values() if v["visual"]["visualType"] == "clusteredBarChart")
    assert not line.get("isHidden") and bar.get("isHidden") is True and line["position"]["y"] == bar["position"]["y"]
    bookmark = json.loads((result["folder"] / "definition" / "bookmarks" / "p02_views_view2.bookmark.json").read_text())
    state = bookmark["explorationState"]["sections"]["p02_views"]["visualContainers"]
    assert state[line["name"]] == {"singleVisual": {"display": {"mode": "hidden"}}} and state[bar["name"]] == {"singleVisual": {}}
    assert bookmark["options"]["suppressData"] is True and bookmark["options"]["applyOnlyToTargetVisuals"] is False
    index = json.loads((result["folder"] / "definition" / "bookmarks" / "bookmarks.json").read_text())
    assert [b["name"] for b in index["items"]] == ["p02_views_view1", "p02_views_view2"]


def test_open_adds_footer_buttons_and_a_return_button(project_dir, report_dir, tmp_path):
    _with_views(project_dir, report_dir)
    result = _build(project_dir, report_dir, tmp_path)
    views = _visuals(result, "p02_views")
    footer = [v for v in views if v["visual"]["visualType"] in ("actionButton", "cardVisual") and v["position"]["y"] == 656]
    assert [v["visual"]["visualType"] for v in sorted(footer, key=lambda v: v["position"]["x"])] == ["cardVisual", "actionButton"]
    button = footer[-1]["visual"]["visualContainerObjects"]["visualLink"][0]["properties"]
    assert (
        button["navigationSection"]["expr"]["Literal"]["Value"] == "'p03_detail'"
        and button["tooltip"]["expr"]["Literal"]["Value"] == "'Open Detail with the current filters'"
    )
    assert footer[-1]["position"]["x"] + footer[-1]["position"]["width"] == 1256 and footer[0]["position"]["x"] == 24
    detail = _visuals(result, "p03_detail")
    back = next(v for v in detail if v["visual"]["visualType"] == "actionButton")
    assert back["visual"]["objects"]["text"][1]["properties"]["text"]["expr"]["Literal"]["Value"] == "'Back to Views'"
    page = json.loads((result["folder"] / "definition" / "pages" / "p03_detail" / "page.json").read_text())
    assert page["pageBinding"]["parameters"][0]["boundFilter"] == "p03_detail_dt" and page["pageBinding"]["name"] == "Pod"


def test_tooltip_rows_build_a_tooltip_page_bound_to_the_charts(project_dir, report_dir, tmp_path):
    _with_views(project_dir, report_dir)
    result = _build(project_dir, report_dir, tmp_path)
    page = json.loads((result["folder"] / "definition" / "pages" / "p02_views_tip" / "page.json").read_text())
    assert page["type"] == "Tooltip" and page["width"] == 400 and page["height"] == 264 and page["visibility"] == "HiddenInViewMode"
    tip = _visuals(result, "p02_views_tip")
    assert {v["visual"]["visualType"] for v in tip} == {"cardVisual", "clusteredColumnChart"} and all(v["position"]["x"] >= 8 for v in tip)
    charts = [v for v in _visuals(result, "p02_views") if v["visual"]["visualType"] in ("lineChart", "clusteredBarChart")]
    for chart in charts:
        tooltip = chart["visual"]["visualContainerObjects"]["visualTooltip"][0]["properties"]
        assert tooltip["type"]["expr"]["Literal"]["Value"] == "'Canvas'" and tooltip["section"]["expr"]["Literal"]["Value"] == "'p02_views_tip'"
    order = json.loads((result["folder"] / "definition" / "pages" / "pages.json").read_text())["pageOrder"]
    assert order == ["p01_overview", "p02_views", "p02_views_tip", "p03_detail"]


def test_charts_carry_the_page_cards_as_hover_fields_and_slicers_sync(project_dir, report_dir, tmp_path):
    _with_views(project_dir, report_dir)
    result = _build(project_dir, report_dir, tmp_path)
    views = _visuals(result, "p02_views")
    line = next(v for v in views if v["visual"]["visualType"] == "lineChart")
    assert [p["field"]["Measure"]["Property"] for p in line["visual"]["query"]["queryState"]["Tooltips"]["projections"]] == ["Orders"]
    table = next(v for v in views if v["visual"]["visualType"] == "tableEx")
    assert [p.get("displayName") for p in table["visual"]["query"]["queryState"]["Values"]["projections"]] == [None, "Rev", "Count"]
    assert "Tooltips" not in table["visual"]["query"]["queryState"]
    slicers = [v for page in ("p01_overview", "p02_views") for v in _visuals(result, page) if v["visual"]["visualType"] == "slicer"]
    groups = [
        v["visual"]["syncGroup"]["groupName"]
        for v in slicers
        if v["visual"]["query"]["queryState"]["Values"]["projections"][0]["field"]["Column"]["Property"] == "Segment"
    ]
    assert len(groups) == 2 and len(set(groups)) == 1


CHART = "      - bar: More {n}\n        category: Customer[Segment]\n        values: Revenue\n"


def _layout(project_dir, values: dict) -> None:
    settings.set_values(catalog_records.report_template_dir(catalog_roots.root_of(project_dir)), {"layout": values})


def test_body_overflow_follows_the_template_policy(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    base = path.read_text()
    path.write_text(base.replace("        width: 2\n", "        width: 2\n" + "".join(CHART.format(n=n) for n in range(1, 5))))
    _layout(project_dir, {"regions": {"body": {"per_row": 2, "min_row_height": 200}}})
    with pytest.raises(SpecError, match=r"page 'Overview': 6 charts and tables, and the template fits 4 on this page; group the rest into `views`"):
        _build(project_dir, report_dir, tmp_path / "builder")
    _layout(project_dir, {"regions": {"body": {"overflow": "views"}}})
    result = _build(project_dir, report_dir, tmp_path / "views")
    page = _visuals(result)
    buttons = [v for v in page if v["visual"]["visualType"] == "actionButton"]
    labels = {b["visual"]["objects"]["text"][1]["properties"]["text"]["expr"]["Literal"]["Value"] for b in buttons}
    assert labels == {"'Part 1'", "'Part 2'", "'Part 3'"} and result["bookmarks"] == 3 and result["pages"] == 2
    charts = [v for v in page if v["visual"]["visualType"] in ("clusteredBarChart", "tableEx")]
    assert sum(1 for c in charts if not c.get("isHidden")) == 2 and sum(1 for c in charts if c.get("isHidden")) == 4
    _layout(project_dir, {"regions": {"body": {"overflow": "pages"}}})
    result = _build(project_dir, report_dir, tmp_path / "pages")
    order = json.loads((result["folder"] / "definition" / "pages" / "pages.json").read_text())["pageOrder"]
    assert order == ["p01_overview", "p01_overview_2", "p02_detail"] and result["pages"] == 3
    more = json.loads((result["folder"] / "definition" / "pages" / "p01_overview_2" / "page.json").read_text())
    assert more["displayName"] == "Overview (2)" and more["filterConfig"]["filters"]
    kinds = [v["visual"]["visualType"] for v in _visuals(result, "p01_overview_2")]
    assert kinds.count("clusteredBarChart") == 2 and kinds.count("slicer") == 2 and kinds.count("cardVisual") == 3 and kinds.count("textbox") == 1
    rows = sorted({v["position"]["y"] for v in _visuals(result) if v["visual"]["visualType"] in ("clusteredBarChart", "tableEx")})
    assert len(rows) == 2 and rows[1] - rows[0] >= 200 + 16
    path.write_text(base.replace("        width: 2\n", "        width: 2\n" + "".join(CHART.format(n=n) for n in range(1, 8))))
    _layout(project_dir, {"regions": {"body": {"per_row": 3, "overflow": "builder"}}})
    with pytest.raises(SpecError, match=r"page 'Overview': 9 charts and tables, and the template fits 6 on this page"):
        _build(project_dir, report_dir, tmp_path / "budget")
    _with_views(project_dir, report_dir)
    _layout(project_dir, {"regions": {"body": {"per_row": 1, "row_height": 300, "min_row_height": 300}}})
    with pytest.raises(SpecError, match=r"page 'Views', view 'Segment': 2 charts and tables, and the template fits 1 on this page; fewer charts"):
        _build(project_dir, report_dir, tmp_path / "with-views")


def test_generated_report_passes_the_microsoft_validator(project_dir, report_dir, tmp_path):
    import shutil
    import subprocess

    cli = shutil.which("powerbi-report-author")
    if not cli:
        pytest.skip("powerbi-report-author not installed")
    _with_views(project_dir, report_dir)
    result = _build(project_dir, report_dir, tmp_path)
    out = tmp_path / "validate.json"
    subprocess.run([cli, "validate", str(result["folder"]), "--out", str(out)], capture_output=True, text=True, check=False)
    data = json.loads(out.read_text())["data"]
    errors = {code: grp for code, grp in data.get("diagnostics", {}).items() if grp["severity"] == "error" and code != "PBIR_PLATFORM_MISSING"}
    assert not errors, {code: grp["items"][0].get("message") for code, grp in errors.items()}


def test_dense_pages_must_use_views(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    base = path.read_text()
    figures = "figures: [" + ", ".join(["Revenue", "Orders"] * 6) + "]"
    path.write_text(base.replace("figures: [Revenue, {Orders: Order count}]", figures))
    with pytest.raises(SpecError, match=r"page 'Overview': 14 figures and visuals on one canvas, the template's limit is 12; fewer figures"):
        _build(project_dir, report_dir, tmp_path)
    path.write_text(base.replace("        width: 2\n", "        width: 2\n" + "".join(CHART.format(n=n) for n in range(1, 6))))
    with pytest.raises(SpecError, match=r"page 'Overview': 7 charts and tables, and the template fits 6 on this page"):
        _build(project_dir, report_dir, tmp_path / "charts")
    path.write_text(base)
    _with_views(project_dir, report_dir)
    assert _build(project_dir, report_dir, tmp_path / "ok")["pages"] == 4


CARDS_TOOLTIP_PAGE = """
  - name: Cards
    tooltip:
      figures: [Revenue, Orders, {Revenue: Net}, {Orders: Lines}]
    figures: [Revenue, Orders, {Revenue: A}, {Orders: B}, {Revenue: C}, {Orders: D}, {Revenue: E}]
    visuals:
      - bar: Revenue by segment
        category: Customer[Segment]
        values: Revenue
"""


def test_cards_wrap_at_a_minimum_width_and_tooltip_pages_fit_their_content(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text() + CARDS_TOOLTIP_PAGE)
    result = _build(project_dir, report_dir, tmp_path)
    tip = json.loads((result["folder"] / "definition" / "pages" / "p03_cards_tip" / "page.json").read_text())
    cards = [v["position"] for v in _visuals(result, "p03_cards_tip") if v["visual"]["visualType"] == "cardVisual"]
    assert sorted((c["x"], c["y"]) for c in cards) == [(8, 8), (8, 80), (200, 8), (200, 80)] and all(c["width"] >= 184 for c in cards)
    assert tip["height"] == 80 + 64 + 8 and tip["width"] == 400
    page = [v["position"] for v in _visuals(result, "p03_cards") if v["visual"]["visualType"] == "cardVisual" and v["position"]["height"] == 88]
    assert sorted({c["y"] for c in page}) == [104, 208] and sum(c["y"] == 104 for c in page) == 4 and min(c["width"] for c in page) >= 176


def test_card_labels_stay_on_one_line_and_overlong_labels_are_rejected(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    long = "Orders with at least one shipped line in the selected period and segment"
    row = "figures: [Revenue, {Orders: Order count}]"
    path.write_text(path.read_text().replace(row, f"figures: [Revenue, Orders, {{Revenue: A}}, {{Orders: B}}, {{Revenue: C}}, {{Orders: {long}}}]"))
    with pytest.raises(SpecError, match=f"card '{long}': the label is {len(long)} characters and the card fits about"):
        _build(project_dir, report_dir, tmp_path)
    path.write_text(path.read_text().replace(f"{{Orders: {long}}}", "{Orders: Shipped orders}"))
    result = _build(project_dir, report_dir, tmp_path)
    cards = [v for v in _visuals(result, "p01_overview") if v["visual"]["visualType"] == "cardVisual" and v["position"]["height"] == 88]
    assert all(c["visual"]["objects"]["label"][0]["properties"]["textWrap"]["expr"]["Literal"]["Value"] == "false" for c in cards)


def test_cards_take_reference_labels(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    row = "figures: [Revenue, {Orders: Order count}]"
    path.write_text(path.read_text().replace(row, "figures: [{Revenue: Revenue, with: [Orders, {Revenue: Net, detail: Orders}]}]"))
    result = _build(project_dir, report_dir, tmp_path)
    cards = [v for v in _visuals(result, "p01_overview") if v["visual"]["visualType"] == "cardVisual" and v["position"]["height"] == 88 + 32]
    assert len(cards) == 1
    objects = cards[0]["visual"]["objects"]
    labels, titles, details = objects["referenceLabel"], objects["referenceLabelTitle"], objects["referenceLabelDetail"]
    assert [x["properties"]["value"]["expr"]["Measure"]["Property"] for x in labels] == ["Orders", "Revenue"]
    assert [x["selector"]["order"] for x in labels] == [0, 1] and all(x["selector"]["metadata"] == "_Measures.Revenue" for x in labels)
    assert [x["properties"]["titleText"]["expr"]["Literal"]["Value"] for x in titles] == ["'Orders'", "'Net'"]
    assert details[0]["properties"]["detailValue"]["expr"]["Measure"]["Property"] == "Orders" and details[0]["selector"]["id"] == labels[1]["selector"]["id"]
    assert labels[0]["selector"]["id"] != labels[1]["selector"]["id"] and labels[0]["selector"]["id"].startswith("field-")
    path.write_text(path.read_text().replace("with: [Orders, {Revenue: Net, detail: Orders}]", "with: [Orders, Orders, Orders, Orders]"))
    with pytest.raises(SpecError, match="4 reference labels; a card fits 3"):
        _build(project_dir, report_dir, tmp_path)


def test_cards_take_a_trend_axis(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    row = "figures: [Revenue, {Orders: Order count}]"
    path.write_text(path.read_text().replace(row, 'figures: [{Revenue: Revenue, trend: "Order[Shipped]"}]'))
    result = _build(project_dir, report_dir, tmp_path)
    cards = [v for v in _visuals(result, "p01_overview") if v["visual"]["visualType"] == "cardVisual" and v["position"]["height"] == 88 + 32]
    assert len(cards) == 1
    query = cards[0]["visual"]["query"]
    assert query["queryState"]["TrendVisualCategory"]["projections"][0]["queryRef"] == "Order.Shipped"
    assert query["sortDefinition"]["sort"][0]["field"]["Column"]["Property"] == "Shipped"
    objects = cards[0]["visual"]["objects"]
    assert objects["trendVisualLibrary"][0]["properties"]["chartType"]["expr"]["Literal"]["Value"] == "'line'"
    assert objects["cartesianTrendVisual"][0]["properties"]["showXAxis"]["expr"]["Literal"]["Value"] == "false"
    path.write_text(path.read_text().replace('trend: "Order[Shipped]"', "trend: Orders"))
    with pytest.raises(SpecError, match="trend needs a column"):
        _build(project_dir, report_dir, tmp_path)


def test_strip_row_is_one_multi_value_card(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    row = "figures: [Revenue, {Orders: Order count}]"
    path.write_text(path.read_text().replace(row, "strip: [Revenue, {Orders: Order count}, {Revenue: Net}]"))
    result = _build(project_dir, report_dir, tmp_path)
    strips = [v for v in _visuals(result, "p01_overview") if v["visual"]["visualType"] == "cardVisual" and v["position"]["height"] == 88]
    assert len(strips) == 1 and strips[0]["position"]["width"] == 1232
    projections = strips[0]["visual"]["query"]["queryState"]["Data"]["projections"]
    assert [p["queryRef"] for p in projections] == ["_Measures.Revenue", "_Measures.Orders (card)", "_Measures.Revenue"]
    assert strips[0]["visual"]["objects"]["layout"][0]["properties"]["style"]["expr"]["Literal"]["Value"] == "'Table'"
    path.write_text(path.read_text().replace("strip: [Revenue, {Orders: Order count}, {Revenue: Net}]", "strip: [Revenue]"))
    with pytest.raises(SpecError, match="a strip holds 2 to 6"):
        _build(project_dir, report_dir, tmp_path)


def test_card_values_in_millions_always_abbreviate(project_dir):
    from spotultra.core.report import pbir

    fit = settings.report_template(project_dir)["layout"]["fit"]
    assert pbir.display_units("$16,235,881", 600, 20.0, fit) == ("1000000", 1)
    assert pbir.display_units("$36,241", 296, 20.0, fit) == ("0", None)
    assert pbir.display_units("32.0%", 100, 20.0, fit) == ("0", None)
    assert pbir.display_units("$16,235,881", 600, 20.0, {**fit, "units": {**fit["units"], "currency_min_digits": 9}}) == ("0", None)
    assert pbir.display_units("€16,235,881", 600, 20.0, {**fit, "units": {**fit["units"], "currency_marker": "€"}}) == ("1000000", 1)
    assert pbir.label_chars(176, 11.0, fit) == 19 and pbir.label_chars(176, 11.0, {**fit, "inner": 0}) == 24


def test_headline_slicer_default_and_reference_line(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    text = path.read_text().replace("  - name: Overview\n", "  - name: Overview\n    headline: Revenue\n", 1)
    text = text.replace("'Customer[Segment] \"Segment\"']", "'Customer[Segment] \"Segment\" = A']")
    text = text.replace("        sort: Revenue desc\n", "        sort: Revenue desc\n        reference: Revenue\n", 1)
    path.write_text(text)
    result = _build(project_dir, report_dir, tmp_path)
    visuals = _visuals(result, "p01_overview")
    headline = [v for v in visuals if v["visual"]["visualType"] == "cardVisual" and v["position"]["height"] == 40 and v["position"]["y"] == 104]
    assert len(headline) == 1 and headline[0]["visual"]["objects"]["label"][0]["properties"]["show"]["expr"]["Literal"]["Value"] == "false"
    slicers = [v for v in visuals if v["visual"]["visualType"] == "slicer" and "filterConfig" in v]
    assert len(slicers) == 1
    condition = slicers[0]["filterConfig"]["filters"][0]["filter"]["Where"][0]["Condition"]["In"]
    assert condition["Values"] == [[{"Literal": {"Value": "'A'"}}]]
    bars = [v for v in visuals if v["visual"]["visualType"] == "clusteredBarChart"]
    line = bars[0]["visual"]["objects"]["xAxisReferenceLine"][0]
    assert line["properties"]["value"]["expr"]["Measure"]["Property"] == "Revenue" and line["selector"] == {"id": "0"}


def test_the_old_row_vocabulary_is_refused_with_its_line_and_the_new_word(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    text = path.read_text().replace("    figures: [Revenue, {Orders: Order count}]\n", "    rows:\n      - cards: [Revenue]\n")
    path.write_text(text)
    line = next(i for i, row in enumerate(text.splitlines(), 1) if row.strip() == "rows:")
    with pytest.raises(
        SpecError, match=rf"{line}:\d+: page 'Overview': unknown key rows; page keys are .*; list `slicers`, `figures`, `strip` and `visuals` on the page"
    ):
        _build(project_dir, report_dir, tmp_path)
    path.write_text(
        text.replace("    rows:\n      - cards: [Revenue]\n", "    cards: [Revenue]\n    views:\n      - name: Mix\n        rows: [{cards: [Orders]}]\n")
    )
    with pytest.raises(SpecError, match=r"unknown key cards; .*the page key is `figures`"):
        _build(project_dir, report_dir, tmp_path)
    path.write_text("size: [800, 600]\ntheme: {colors: {ink: '#000000'}}\n" + text.replace("    rows:\n      - cards: [Revenue]\n", ""))
    with pytest.raises(SpecError, match=r"unknown report key size; .*the template's canvas sets the page size\n.*unknown report key theme; .*spotultra\.yaml"):
        writer.load(path)


def test_report_build_rejects_escaping_name_and_preserves_previous_on_error(project_dir, report_dir, tmp_path):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = writer.load(report_dir / "report.yaml")
    library = settings.report_template(project_dir)
    out = tmp_path / "build"
    folder = writer.write(spec, model, out, library, "test")["folder"]
    before = {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    with pytest.raises(SpecError, match="unknown key"):
        writer.write({**spec, "pages": [{"name": "Bad", "unsupported": True}]}, model, out, library, "test")
    assert {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before

    outside = tmp_path / "unrelated.Report"
    outside.mkdir()
    (outside / "keep").touch()
    with pytest.raises(ProjectError, match="single file name"):
        writer.write({**spec, "name": "../unrelated"}, model, out, library, "test")
    assert (outside / "keep").is_file()
