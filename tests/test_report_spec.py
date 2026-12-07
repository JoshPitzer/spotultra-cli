import json

import pytest
import yaml
from catalog_test_support import MODEL_PROJECT, WORKSPACE, use_slotted_template
from pbip_test_support import published_tree
from visual_test_support import template_rules

from spotultra.core import settings
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import query as report_query
from spotultra.core.report import writer
from spotultra.errors import SpecError


def _build(project_dir, report_dir, tmp_path):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = writer.load(report_dir / "report.yaml")
    shipped = settings.report_template(catalog_roots.catalog_root())
    return writer.write(spec, model, tmp_path / "out", shipped, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")


def test_builds_pages_and_visuals(project_dir, report_dir, tmp_path):
    result = _build(project_dir, report_dir, tmp_path)
    assert result["pages"] == 2
    tree = published_tree(result["folder"], tmp_path)
    pages = json.loads((tree / "definition" / "pages" / "pages.json").read_text())
    assert pages["pageOrder"] == ["p01_overview", "p02_detail"]
    detail = json.loads((tree / "definition" / "pages" / "p02_detail" / "page.json").read_text())
    assert detail["pageBinding"]["type"] == "Drillthrough" and detail["visibility"] == "HiddenInViewMode"
    pbir = json.loads((tree / "definition.pbir").read_text())
    assert pbir["datasetReference"]["byConnection"] == {
        "connectionString": "Data Source=powerbi://example/Test;Initial Catalog=Shop;semanticmodelid=11111111-1111-1111-1111-111111111111"
    }


def test_visuals_take_the_visual_slots_in_order_and_share_the_room_unused_slots_leave(project_dir, report_dir, tmp_path):
    use_slotted_template()
    visuals = _visuals(_build(project_dir, report_dir, tmp_path))
    chart, table = (next(v["position"] for v in visuals if v["visual"]["visualType"] == kind) for kind in ("clusteredBarChart", "tableEx"))
    places = [slot for slot in settings.report_template(catalog_roots.catalog_root())["layout"]["slots"] if slot["role"] == "visual"]
    assert [(v["x"], v["y"], v["width"]) for v in (chart, table)] == [(slot["x"], slot["y"], slot["width"]) for slot in places[:2]]
    assert chart["y"] + chart["height"] == table["y"] + table["height"] == max(slot["y"] + slot["height"] for slot in places)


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
    shipped = {**settings.report_template(catalog_roots.catalog_root()), "rules": rules}
    return writer.write(spec, model, tmp_path / "out", shipped, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")


def test_cards_bind_the_zero_companion_and_keep_the_measure_name(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("figures: [Revenue, {Orders: Order count}]", "figures: [Revenue, Orders, {Orders: Order count}]"))
    result = _build_with_rules(project_dir, report_dir, tmp_path, settings.report_template(catalog_roots.catalog_root())["rules"])
    visuals = [
        json.loads(p.read_text())
        for p in (published_tree(result["folder"], tmp_path) / "definition" / "pages" / "p01_overview" / "visuals").glob("*/visual.json")
    ]
    projections = [v["visual"]["query"]["queryState"]["Data"]["projections"][0] for v in visuals if v["visual"]["visualType"] == "cardVisual"]
    assert sorted((p["field"]["Measure"]["Property"], p.get("displayName")) for p in projections) == [
        ("Orders (card)", "Order count"),
        ("Orders (card)", "Orders"),
        ("Revenue", None),
    ]


def test_cards_bind_the_template_companion_of_a_count(project_dir, report_dir, tmp_path):
    result = _build(project_dir, report_dir, tmp_path)
    visuals = [
        json.loads(p.read_text())
        for p in (published_tree(result["folder"], tmp_path) / "definition" / "pages" / "p01_overview" / "visuals").glob("*/visual.json")
    ]
    bound = {
        v["visual"]["query"]["queryState"]["Data"]["projections"][0]["field"]["Measure"]["Property"]
        for v in visuals
        if v["visual"]["visualType"] == "cardVisual"
    }
    assert bound == {"Revenue", "Orders (card)"} and result["warnings"] == []


def test_cards_bind_the_companion_by_the_template_suffix_when_the_model_has_no_expression(project_dir, report_dir, tmp_path):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    for table in model.tables:
        for measure in table.measures:
            measure.zero_for = None
    spec, shipped = writer.load(report_dir / "report.yaml"), settings.report_template(catalog_roots.catalog_root())
    result = writer.write(spec, model, tmp_path / "out", shipped, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")
    visuals = [
        json.loads(p.read_text())
        for p in (published_tree(result["folder"], tmp_path) / "definition" / "pages" / "p01_overview" / "visuals").glob("*/visual.json")
    ]
    bound = {
        v["visual"]["query"]["queryState"]["Data"]["projections"][0]["field"]["Measure"]["Property"]
        for v in visuals
        if v["visual"]["visualType"] == "cardVisual"
    }
    assert bound == {"Revenue", "Orders (card)"}


def test_check_warns_on_a_wide_measureless_grid(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    wide = "values: Order[Id], Order[Amount], Order[Shipped], Customer[Segment]"
    path.write_text(path.read_text().replace("values: Order[Id], Revenue", wide))
    result = _build_with_rules(project_dir, report_dir, tmp_path, settings.report_template(catalog_roots.catalog_root())["rules"])
    assert len(result["warnings"]) == 1
    assert result["warnings"][0].startswith("table 'Orders': 4 columns from 2 tables and no measure") and "add a measure" in result["warnings"][0]
    path.write_text(path.read_text().replace(wide, wide + ", Revenue"))
    assert (
        _build_with_rules(project_dir, report_dir, tmp_path / "with_measure", settings.report_template(catalog_roots.catalog_root())["rules"])["warnings"] == []
    )


def _visuals(result, page="p01_overview"):
    return [
        json.loads(p.read_text())
        for p in sorted((published_tree(result["folder"], result["folder"].parent) / "definition" / "pages" / page / "visuals").glob("*/visual.json"))
    ]


def _prop(visual, obj, key):
    return visual["visual"]["objects"][obj][0]["properties"][key]["expr"]["Literal"]["Value"]


def test_power_bi_theme_is_the_template_structure_with_its_slots_filled(project_dir, report_dir, tmp_path):
    from spotultra.core.report import theme as theme_mod

    template = settings.report_template(catalog_roots.catalog_root())
    values = theme_mod.values_of(template["theme"], template["layout"])
    result = _build(project_dir, report_dir, tmp_path)
    published = json.loads((published_tree(result["folder"], tmp_path) / "StaticResources" / "RegisteredResources" / "SpotUltra.json").read_text())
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
    assert "{{" not in json.dumps([json.loads(p.read_text()) for p in published_tree(result["folder"], tmp_path).rglob("*.json")])
    with pytest.raises(SpecError, match=r"styles\.yaml has no `button` section"):
        theme_mod.Theme.from_data(values, None, template["power-bi-theme"], broken).style("button")


def test_label_defaults_come_from_the_rules_and_a_slicer_takes_its_slot_mode_or_the_rules_default(project_dir, report_dir, tmp_path):
    from spotultra.core.report import theme as theme_mod

    use_slotted_template()

    def modes(found):
        return [v["visual"]["objects"]["data"][0]["properties"]["mode"]["expr"]["Literal"]["Value"] for v in found if v["visual"]["visualType"] == "slicer"]

    template = catalog_records.report_template_dir(catalog_roots.catalog_root())
    rules = yaml.safe_load((template / "rules.yaml").read_text())
    assert theme_mod.rule_problems(rules) == [] and theme_mod.rule_problems({"labels": {}}) == [
        f"`{s}` section is missing" for s in theme_mod.RULE_SECTIONS if s != "labels"
    ]
    rules["labels"]["default"], rules["slicers"]["default"], rules["slicers"]["modes"]["tiles"] = False, "list", "Basic"
    (template / "rules.yaml").write_text(yaml.safe_dump(rules))
    visuals = _visuals(_build(project_dir, report_dir, tmp_path))
    bar = next(v for v in visuals if v["visual"]["visualType"] == "clusteredBarChart")
    assert bar["visual"]["objects"]["labels"][0]["properties"]["show"]["expr"]["Literal"]["Value"] == "false"
    assert modes(visuals) == ["'Between'", "'Dropdown'"]
    between, listed = (v for v in visuals if v["visual"]["visualType"] == "slicer")
    assert _prop(between, "slider", "show") == "false" and _prop(listed, "selection", "singleSelect") == "false"
    path = report_dir / "report.yaml"
    original = path.read_text()
    path.write_text(original.replace("slicers: ['Order[Shipped]', 'Customer[Segment] \"Segment\"']", "slicers: ['Customer[Segment] \"Segment\"']"))
    assert modes(_visuals(_build(project_dir, report_dir, tmp_path / "default"))) == ["'Dropdown'"]
    path.write_text(original.replace("'Customer[Segment] \"Segment\"'", "'Customer[Segment] tiles'"))
    assert "'Basic'" in json.dumps(_visuals(_build(project_dir, report_dir, tmp_path / "tiles")))
    del rules["slicers"]
    (template / "rules.yaml").write_text(yaml.safe_dump(rules))
    with pytest.raises(SpecError, match=r"rules\.yaml: `slicers` section is missing"):
        _build(project_dir, report_dir, tmp_path / "missing")


def test_fit_samples_come_from_the_template(project_dir, report_dir, tmp_path):
    template = catalog_records.report_template_dir(catalog_roots.catalog_root())
    page = yaml.safe_load((template / "layout.yaml").read_text())
    page["fit"]["samples"]["measure"], page["fit"]["samples"]["currency"] = "9", "$9"
    (template / "layout.yaml").write_text(yaml.safe_dump(page))
    cards = [v for v in _visuals(_build(project_dir, report_dir, tmp_path)) if v["visual"]["visualType"] == "cardVisual"]
    units = [
        c["visual"]["objects"]["value"][0]["properties"]["labelDisplayUnits"]["expr"]["Literal"]["Value"]
        for c in cards
        if "labelDisplayUnits" in c["visual"]["objects"]["value"][0]["properties"]
    ]
    assert units and set(units) == {"'0'"}


def test_template_problems_name_every_key_the_writer_reads(project_dir):
    from spotultra.core.report import theme as theme_mod
    from spotultra.core.report.template import validation as template_validation

    use_slotted_template()

    template = settings.report_template(catalog_roots.catalog_root())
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
        ("layout", "`tooltip.row_heights` must give a whole number above zero for:\nfigures\nvisuals"),
        ("visuals", "`bar.style` must be one of:\nchart\ngrid\nplain"),
        ("visuals", "`pie` must be a mapping"),
        ("rules", "`labels.series` must be true or false"),
        ("rules", "`slicers.default` must be one of the modes:\nbetween\ndropdown\nlist\ntiles"),
        (
            "rules",
            "`behaviour.report` must give true or false for:\nuse_stylable_visual_container_header\ndefault_drill_filter_other_visuals\n"
            "allow_change_filter_types",
        ),
        ("styles", "`wording.open_button` may use only:\n{name}"),
        ("styles", "`wording.back_button`: unbalanced braces"),
        ("styles", "`chart.nulls` is missing"),
        ("layout", "`slots[10].visual.visual` must belong to the reviewed chart family"),
    ]
    assert found == expected, found
    assert template_validation.template_problems({"theme": []}) == [("theme", "must be a mapping")]


def test_template_problems_refuse_what_an_agent_might_write(project_dir):
    from spotultra.core.report import theme as theme_mod
    from spotultra.core.report.template import validation as template_validation

    template = settings.report_template(catalog_roots.catalog_root())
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
        ("theme", "`name` (it names the theme file) must be:\nletters\ndigits\nspaces\n_\n-"),
        ("theme", "`fonts.axis` must be a number above zero (a visual property)"),
        ("theme", "`colors.ink` must be a colour such as #1B8CF5"),
        ("theme", "`data_colors` must be colours such as #1B8CF5"),
        ("layout", "`canvas.gap` must not be below zero"),
        ("layout", '`fit.units.other_scale` must be a whole number as text, such as "1000"'),
        ("rules", "`limits.strip_min` must not exceed `limits.strip_max`"),
        ("rules", "`card_zero.suffix` must be text"),
        ("rules", "`grid_cost.style` must be one of:\nchart\ngrid\nplain"),
        ("rules", "`prior_year.name`: a placeholder takes no format or conversion"),
        ("rules", "`prior_year.name` must hold {measure}, or every compared measure gets the same name"),
        ("styles", "`card.objects.value` must be a list of entries, each with `properties`"),
        ("styles", "`chart.low` must be a colour or a slot"),
        ("styles", "`wording.view_button`: a placeholder takes no format or conversion"),
    ], found
    assert template_validation.template_problems(template, {"colours": {"ink": "#000000"}}) == [
        ("theme", "the override names no theme value `colours`; layout for layout.yaml, and the theme holds:\nname\ndata_colors\ncolors\nfonts\nbrand")
    ]
    assert theme_mod.values_of(template["theme"], template["layout"], {"layout": {"canvas": {"width": 800}}})["layout"]["canvas"]["width"] == 800


def test_visual_titles_gradient_and_date_names_follow_the_template(project_dir, report_dir, tmp_path):
    from spotultra.core.model import spec as model_spec

    template = catalog_records.report_template_dir(catalog_roots.catalog_root())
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
    model, _ = model_spec.load(project_dir / "model.yaml", text=text, rules=settings.rules(catalog_roots.catalog_root()))
    prior = next(m for m in model.table("_Measures").measures if m.name == "Revenue Prior Year")
    assert prior.expr == "CALCULATE([Revenue], SAMEPERIODLASTYEAR('Calendar'[Day]))"
    with pytest.raises(SpecError, match="compare: needs a Calendar table with a Day column"):
        model_spec.load(project_dir / "model.yaml", text=text.replace("  Calendar:\n", "  Cal:\n"), rules=settings.rules(catalog_roots.catalog_root()))


def test_quarter_label_folder_else_sort_split_and_chart_styles_follow_the_template(project_dir, report_dir, tmp_path):
    from spotultra.core.discovery import draft
    from spotultra.core.model import spec as model_spec

    template = catalog_records.report_template_dir(catalog_roots.catalog_root())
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
    text = draft.model_yaml("Shop", profile, {}, settings.rules(catalog_roots.catalog_root()), 100)
    assert 'each "Q" & Text.From(Date.QuarterOfYear([Date])) & "/" & Text.From(Date.Year([Date]))' in text
    assert "  SalesOrder:\n" in text and "Sales Order" not in text
    model_text = (project_dir / "model.yaml").read_text().replace("name: Shop\n", "name: Shop\ncompare: {prior_year: [Revenue]}\n")
    model_text = model_text.replace("measures:\n", "  Date:\n    m: '#table(type table [Date = date], {})'\n    columns: {Date: date}\nmeasures:\n", 1)
    model, _ = model_spec.load(project_dir / "model.yaml", text=model_text, rules=settings.rules(catalog_roots.catalog_root()))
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


def test_transform_subtitle_databars_and_tile_slicers_follow_the_template(project_dir, report_dir, tmp_path):
    template = catalog_records.report_template_dir(catalog_roots.catalog_root())
    styles = yaml.safe_load((template / "styles.yaml").read_text())
    styles["text_runs"]["page_subtitle"]["transform"] = "upper"
    (template / "styles.yaml").write_text(yaml.safe_dump(styles, sort_keys=False))
    path = report_dir / "report.yaml"
    text = path.read_text().replace("  - name: Overview\n", "  - name: Overview\n    subtitle: active only\n", 1)
    text = text.replace(
        "slicers: ['Order[Shipped]', 'Customer[Segment] \"Segment\"']", "slicers: ['Order[Shipped]', 'Customer[Segment] tiles \"Segment\" = A']"
    )
    text = text.replace("      - bar: Revenue by segment\n", "      - bar: Revenue by segment\n        subtitle: by customer segment\n", 1)
    text = text.replace("      - table: Orders\n", "      - table: Orders\n        databars: true\n", 1)
    path.write_text(text)
    visuals = _visuals(_build(project_dir, report_dir, tmp_path))
    bar = next(v for v in visuals if v["visual"]["visualType"] == "clusteredBarChart")
    table = next(v for v in visuals if v["visual"]["visualType"] == "tableEx")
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
    assert "data" not in tiles["visual"]["objects"] and [sorted(card) for card in tiles["filterConfig"]["filters"]] == [["field", "name", "type"]]
    held = tiles["visual"]["objects"]["general"][0]["properties"]["filter"]["filter"]
    assert held["Where"][0]["Condition"]["In"]["Values"] == [[{"Literal": {"Value": "'A'"}}]]


def test_review_edges_are_refused_or_honoured(project_dir, report_dir, tmp_path):
    from spotultra.core.report.template import validation as template_validation

    template = settings.report_template(catalog_roots.catalog_root())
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
        ("visuals", "`bar.roles.sort` collides with one of:\na key every visual takes\nan option\na text-box key"),
        ("visuals", "`line.options`: `databars` applies to the grid style only"),
        ("visuals", "`table.options`: `sparkles` is not an option the writer knows:\nheatmap\ndatabars"),
        ("rules", "`slicers.modes.tiles.objects.general` must be a list of entries, each with `properties`"),
        ("rules", "slicers.modes.chips.objects.general[0].properties.orientation: slot {{layout.nope}} names no theme value"),
        ("styles", "`heatmap.bogus` is not a key of a styles section:\nobjects\nlow\nhigh\nnulls"),
        ("styles", "`wording.extra` is not a wording the writer uses"),
    ]
    assert template_validation.template_problems({**template, "layout": {**template["layout"], "corner": 4}}) == [
        ("layout", "`corner` is not a layout value the writer reads; the layout holds:\ncanvas\norder\nregions\nbuttons\nbudgets\ntooltip\nfit\nslots")
    ]
    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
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
    theme = json.loads((published_tree(result["folder"], tmp_path) / "StaticResources" / "RegisteredResources" / "SpotUltra.json").read_text())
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
    pages = """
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
  - name: More
    visuals:
      - line: Labelled line
        category: Order[Shipped]
        values: Revenue
        labels: true
      - bar: Two measures
        category: Customer[Segment]
        values: Revenue, Orders
"""
    path.write_text(path.read_text().replace("  - name: Detail\n", pages + "  - name: Detail\n"))
    result = _build(project_dir, report_dir, tmp_path)
    by_type = {}
    for v in [*_visuals(result, "p02_labels"), *_visuals(result, "p03_more")]:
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


def test_a_visual_takes_a_measure_compared_with_a_number_and_a_page_refuses_it(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    text = path.read_text()
    path.write_text(text.replace("Order[Id] not in 0", "Revenue >= 1.5"))
    result = _build(project_dir, report_dir, tmp_path)
    table = next(v for v in _visuals(result) if v["visual"]["visualType"] == "tableEx")
    [held] = table["filterConfig"]["filters"]
    compared = held["filter"]["Where"][0]["Condition"]["Comparison"]
    assert held["type"] == "Advanced" and held["field"]["Measure"]["Property"] == "Revenue"
    assert compared["ComparisonKind"] == 2 and compared["Right"]["Literal"]["Value"] == "1.5D"
    assert compared["Left"]["Measure"]["Property"] == "Revenue"
    assert all("1.5" not in query for query in dict(report_query.visual_queries(result["folder"])).values())
    path.write_text(text.replace("Customer[Segment] in A, B", "Revenue > 0"))
    with pytest.raises(SpecError, match="a measure filters a visual, not a page"):
        _build(project_dir, report_dir, tmp_path)


def test_top_n_ranks_the_first_column_by_a_measure(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("        values: Order[Id], Revenue\n", "        values: Order[Id], Revenue\n        top: 5 by Revenue\n"))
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


def test_the_title_and_slicers_take_their_slots_and_slicers_share_the_room_an_unused_slot_leaves(project_dir, report_dir, tmp_path):
    use_slotted_template()
    result = _build(project_dir, report_dir, tmp_path)
    visuals = _visuals(result)
    places = settings.report_template(catalog_roots.catalog_root())["layout"]["slots"]
    held = next(slot for slot in places if slot["role"] == "title")
    rooms = [slot for slot in places if slot["role"] == "slicer"]
    title = next(v for v in visuals if v["visual"]["visualType"] == "textbox")
    assert [title["position"][key] for key in ("x", "y", "width", "height")] == [held[key] for key in ("x", "y", "width", "height")]
    slicers = sorted((v["position"] for v in visuals if v["visual"]["visualType"] == "slicer"), key=lambda p: p["x"])
    assert (
        len(slicers) == 2 < len(rooms) and slicers[0]["x"] == rooms[0]["x"] and slicers[-1]["x"] + slicers[-1]["width"] == rooms[-1]["x"] + rooms[-1]["width"]
    )
    assert slicers[0]["x"] + slicers[0]["width"] < slicers[1]["x"] and all(p["y"] == rooms[0]["y"] and p["height"] == rooms[0]["height"] for p in slicers)
    theme = json.loads((published_tree(result["folder"], tmp_path) / "StaticResources" / "RegisteredResources" / "SpotUltra.json").read_text())
    assert theme["visualStyles"]["textbox"]["*"]["padding"] == [{"top": 0, "bottom": 0, "left": 0, "right": 0}]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("headline", "Revenue"),
        ("strip", "[Revenue, Orders]"),
        ("open", "[Detail]"),
        ("views", "[{name: Trend, visuals: [{line: Revenue by ship date, category: 'Order[Shipped]', values: Revenue}]}]"),
    ],
)
def test_a_page_key_the_template_holds_no_slot_for_is_refused(project_dir, report_dir, tmp_path, key, value):
    use_slotted_template()
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("  - name: Overview\n", f"  - name: Overview\n    {key}: {value}\n", 1))
    with pytest.raises(SpecError, match=f"page 'Overview': the template places a page by its slots and holds none for `{key}`"):
        _build(project_dir, report_dir, tmp_path)


def test_a_page_holding_more_than_the_template_has_slots_for_is_told_to_move_the_rest(project_dir, report_dir, tmp_path):
    use_slotted_template()
    path = report_dir / "report.yaml"
    base = path.read_text()
    path.write_text(base.replace("figures: [Revenue, {Orders: Order count}]", "figures: [Revenue, Orders, {Revenue: A}, {Orders: B}, {Revenue: C}]"))
    with pytest.raises(SpecError, match="page 'Overview': 5 figures and the template holds 4 figure slots; move the rest to another page"):
        _build(project_dir, report_dir, tmp_path / "figures")
    chart = "      - bar: More {n}\n        category: Customer[Segment]\n        values: Revenue\n"
    path.write_text(base.replace("      - table: Orders\n", "".join(chart.format(n=n) for n in range(1, 4)) + "      - table: Orders\n"))
    with pytest.raises(SpecError, match="page 'Overview': 5 visuals and the template holds 4 visual slots; move the rest to another page"):
        _build(project_dir, report_dir, tmp_path / "visuals")
    path.write_text(base.replace("slicers: ['Order[Shipped]', ", "slicers: ['Order[Shipped]', 'Order[Id]', 'Order[Amount]', "))
    with pytest.raises(SpecError, match="page 'Overview': 4 slicers and the template holds 3 slicer slots; move the rest to another page"):
        _build(project_dir, report_dir, tmp_path / "slicers")


def test_project_theme_overrides_the_library_theme(project_dir, report_dir, tmp_path):
    from spotultra.core import project as proj
    from spotultra.core.report import theme as theme_mod

    (project_dir / "brand.yaml").write_text("colors: {ink: '#101010', accent: '#FF6600'}\ndata_colors: ['#FF6600', '#0066FF']\n")
    (project_dir / "spotultra.yaml").write_text(f"project: {MODEL_PROJECT}\nname: Shop\nworkspace: {WORKSPACE}\ntheme: brand.yaml\n")
    project = proj.load(project_dir)
    data = theme_mod.merged(settings.report_template(catalog_roots.catalog_root())["theme"], project.theme)
    assert data["colors"]["ink"] == "#101010" and data["colors"]["muted"] == settings.report_template(catalog_roots.catalog_root())["theme"]["colors"]["muted"]
    assert data["data_colors"] == ["#FF6600", "#0066FF"] and data["fonts"] == settings.report_template(catalog_roots.catalog_root())["theme"]["fonts"]
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = writer.load(report_dir / "report.yaml")
    result = writer.write(
        spec,
        model,
        tmp_path / "out",
        settings.report_template(catalog_roots.catalog_root()),
        "powerbi://example/Test",
        "11111111-1111-1111-1111-111111111111",
        None,
        project.theme,
    )
    published = json.loads((published_tree(result["folder"], tmp_path) / "StaticResources" / "RegisteredResources" / "SpotUltra.json").read_text())
    assert published["dataColors"] == ["#FF6600", "#0066FF"] and published["foreground"] == "#101010"
    (project_dir / "spotultra.yaml").write_text(f"project: {MODEL_PROJECT}\nname: Shop\nworkspace: {WORKSPACE}\ntheme: {{logo: x}}\n")
    with pytest.raises(Exception, match="theme"):
        proj.load(project_dir)


TOOLTIP_PAGE = """
  - name: Trends
    tooltip:
      figures: [Orders]
      visuals:
        - column: Revenue by ship date
          category: Order[Shipped]
          values: Revenue
    slicers: ['Customer[Segment] "Segment"']
    figures: [Revenue, Orders]
    visuals:
      - line: Revenue by ship date
        category: Order[Shipped]
        values: Revenue
      - bar: Revenue by segment
        category: Customer[Segment]
        values: Revenue
      - table: Segments
        values: ["Customer[Segment]", {Revenue: Rev}, {Orders: Count}]
"""


def _with_tooltip_page(project_dir, report_dir):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("  - name: Detail\n", TOOLTIP_PAGE + "  - name: Detail\n"))


def test_tooltip_rows_build_a_tooltip_page_bound_to_the_charts(project_dir, report_dir, tmp_path):
    _with_tooltip_page(project_dir, report_dir)
    result = _build(project_dir, report_dir, tmp_path)
    page = json.loads((published_tree(result["folder"], tmp_path) / "definition" / "pages" / "p02_trends_tip" / "page.json").read_text())
    assert page["type"] == "Tooltip" and page["width"] == 400 and page["height"] == 264 and page["visibility"] == "HiddenInViewMode"
    tip = _visuals(result, "p02_trends_tip")
    assert {v["visual"]["visualType"] for v in tip} == {"cardVisual", "clusteredColumnChart"} and all(v["position"]["x"] >= 8 for v in tip)
    charts = [v for v in _visuals(result, "p02_trends") if v["visual"]["visualType"] in ("lineChart", "clusteredBarChart")]
    assert len(charts) == 2
    for chart in charts:
        tooltip = chart["visual"]["visualContainerObjects"]["visualTooltip"][0]["properties"]
        assert tooltip["type"]["expr"]["Literal"]["Value"] == "'Canvas'" and tooltip["section"]["expr"]["Literal"]["Value"] == "'p02_trends_tip'"
    order = json.loads((published_tree(result["folder"], tmp_path) / "definition" / "pages" / "pages.json").read_text())["pageOrder"]
    assert order == ["p01_overview", "p02_trends", "p02_trends_tip", "p03_detail"]


@pytest.mark.parametrize("length", [45, 46, 61])
def test_long_page_names_fit_pbir_ids_and_keep_tooltip_links(project_dir, report_dir, tmp_path, length):
    _with_tooltip_page(project_dir, report_dir)
    title = "T" * length
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("name: Trends", f"name: {title}"))
    result = _build(project_dir, report_dir, tmp_path)
    pages = published_tree(result["folder"], tmp_path) / "definition" / "pages"
    order = json.loads((pages / "pages.json").read_text())["pageOrder"]
    main, tip = order[1:3]
    assert main == ("p02_" + title.lower())[:50]
    assert len(set(order)) == len(order) and all(len(page_id) <= 50 for page_id in order)
    assert json.loads((pages / main / "page.json").read_text())["displayName"] == title
    assert json.loads((pages / tip / "page.json").read_text())["name"] == tip
    visuals = _visuals(result, main)
    assert all(len(v["name"]) <= 50 for v in visuals)
    assert len({v["name"] for v in visuals}) == len(visuals)
    chart = next(v["visual"] for v in visuals if v["visual"]["visualType"] == "lineChart")
    section = chart["visualContainerObjects"]["visualTooltip"][0]["properties"]["section"]
    assert section["expr"]["Literal"]["Value"] == f"'{tip}'"


def test_charts_carry_the_page_cards_as_hover_fields_and_slicers_sync(project_dir, report_dir, tmp_path):
    _with_tooltip_page(project_dir, report_dir)
    result = _build(project_dir, report_dir, tmp_path)
    trends = _visuals(result, "p02_trends")
    line = next(v for v in trends if v["visual"]["visualType"] == "lineChart")
    assert [p["field"]["Measure"]["Property"] for p in line["visual"]["query"]["queryState"]["Tooltips"]["projections"]] == ["Orders"]
    table = next(v for v in trends if v["visual"]["visualType"] == "tableEx")
    assert [p.get("displayName") for p in table["visual"]["query"]["queryState"]["Values"]["projections"]] == [None, "Rev", "Count"]
    assert "Tooltips" not in table["visual"]["query"]["queryState"]
    slicers = [v for page in ("p01_overview", "p02_trends") for v in _visuals(result, page) if v["visual"]["visualType"] == "slicer"]
    groups = [
        v["visual"]["syncGroup"]["groupName"]
        for v in slicers
        if v["visual"]["query"]["queryState"]["Values"]["projections"][0]["field"]["Column"]["Property"] == "Segment"
    ]
    assert len(groups) == 2 and len(set(groups)) == 1


@pytest.mark.parametrize("slicer", ["Order[Shipped] = 2024-01-01", "Order[Amount] between = 10", "Order[Shipped] dropdown = 2024-01-01"])
def test_a_default_on_a_range_or_date_slicer_is_refused(project_dir, report_dir, tmp_path, slicer):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("slicers: ['Order[Shipped]', ", f"slicers: ['{slicer}', ", 1))
    with pytest.raises(SpecError, match=r"a default \(`= value`\) preselects values of a text or number column"):
        _build(project_dir, report_dir, tmp_path)


def test_slicers_in_one_sync_group_carry_the_same_default(project_dir, report_dir, tmp_path):
    _with_tooltip_page(project_dir, report_dir)
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("'Customer[Segment] \"Segment\"']", "'Customer[Segment] \"Segment\" = A']", 1))
    result = _build(project_dir, report_dir, tmp_path)
    slicers = [v for page in ("p01_overview", "p02_trends") for v in _visuals(result, page) if v["visual"]["visualType"] == "slicer"]
    segment = [v for v in slicers if v["visual"]["query"]["queryState"]["Values"]["projections"][0]["field"]["Column"]["Property"] == "Segment"]
    held = [v["visual"]["objects"]["general"][0]["properties"]["filter"] for v in segment]
    assert len(held) == 2 and held[0] == held[1]
    assert held[0]["filter"]["Where"][0]["Condition"]["In"]["Values"] == [[{"Literal": {"Value": "'A'"}}]]
    assert report_query.slicer_defaults(result["folder"]) == 2
    shipped = next(v for v in slicers if v not in segment)
    assert "general" not in shipped["visual"]["objects"]


def test_different_defaults_in_one_sync_group_are_refused(project_dir, report_dir, tmp_path):
    _with_tooltip_page(project_dir, report_dir)
    path = report_dir / "report.yaml"
    text = path.read_text().replace("'Customer[Segment] \"Segment\"']", "'Customer[Segment] \"Segment\" = A']", 1)
    path.write_text(text.replace("slicers: ['Customer[Segment] \"Segment\"']", "slicers: ['Customer[Segment] \"Segment\" = B']", 1))
    with pytest.raises(SpecError, match=r"slicers on Customer\.Segment stay in step across pages and hold different defaults"):
        _build(project_dir, report_dir, tmp_path)


def test_generated_report_passes_the_microsoft_validator(project_dir, report_dir, tmp_path):
    import shutil
    import subprocess

    cli = shutil.which("powerbi-report-author")
    if not cli:
        pytest.skip("powerbi-report-author not installed")
    _with_tooltip_page(project_dir, report_dir)
    result = _build(project_dir, report_dir, tmp_path)
    out = tmp_path / "validate.json"
    subprocess.run([cli, "validate", str(published_tree(result["folder"], tmp_path)), "--out", str(out)], capture_output=True, text=True, check=False)
    data = json.loads(out.read_text())["data"]
    errors = {code: grp for code, grp in data.get("diagnostics", {}).items() if grp["severity"] == "error" and code != "PBIR_PLATFORM_MISSING"}
    assert not errors, {code: grp["items"][0].get("message") for code, grp in errors.items()}


CARDS_TOOLTIP_PAGE = """
  - name: Cards
    tooltip:
      figures: [Revenue, Orders, {Revenue: Net}, {Orders: Lines}]
    figures: [Revenue, Orders, {Revenue: A}, {Orders: B}]
    visuals:
      - bar: Revenue by segment
        category: Customer[Segment]
        values: Revenue
"""


def test_figures_take_their_slots_and_a_tooltip_page_fits_its_content(project_dir, report_dir, tmp_path):
    use_slotted_template()
    path = report_dir / "report.yaml"
    path.write_text(path.read_text() + CARDS_TOOLTIP_PAGE)
    result = _build(project_dir, report_dir, tmp_path)
    tip = json.loads((published_tree(result["folder"], tmp_path) / "definition" / "pages" / "p03_cards_tip" / "page.json").read_text())
    cards = [v["position"] for v in _visuals(result, "p03_cards_tip") if v["visual"]["visualType"] == "cardVisual"]
    assert sorted((c["x"], c["y"]) for c in cards) == [(8, 8), (8, 80), (200, 8), (200, 80)] and all(c["width"] >= 184 for c in cards)
    assert tip["height"] == 80 + 64 + 8 and tip["width"] == 400
    places = [slot for slot in settings.report_template(catalog_roots.catalog_root())["layout"]["slots"] if slot["role"] == "figure"]
    page = sorted((v["position"] for v in _visuals(result, "p03_cards") if v["visual"]["visualType"] == "cardVisual"), key=lambda p: p["x"])
    assert [(c["x"], c["y"], c["width"], c["height"]) for c in page] == [(slot["x"], slot["y"], slot["width"], slot["height"]) for slot in places]


def test_card_labels_stay_on_one_line_and_overlong_labels_are_rejected(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    long = "Orders with at least one shipped line in the selected period and segment"
    row = "figures: [Revenue, {Orders: Order count}]"
    path.write_text(path.read_text().replace(row, f"figures: [Revenue, Orders, {{Revenue: A}}, {{Orders: {long}}}]"))
    with pytest.raises(SpecError, match=f"card '{long}': the label is {len(long)} characters and the card fits about"):
        _build(project_dir, report_dir, tmp_path)
    path.write_text(path.read_text().replace(f"{{Orders: {long}}}", "{Orders: Shipped orders}"))
    result = _build(project_dir, report_dir, tmp_path)
    cards = [v for v in _visuals(result, "p01_overview") if v["visual"]["visualType"] == "cardVisual"]
    assert len(cards) == 4 and all(c["visual"]["objects"]["label"][0]["properties"]["textWrap"]["expr"]["Literal"]["Value"] == "false" for c in cards)


def test_cards_take_reference_labels(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    row = "figures: [Revenue, {Orders: Order count}]"
    path.write_text(path.read_text().replace(row, "figures: [{Revenue: Revenue, with: [Orders, {Revenue: Net, detail: Orders}]}]"))
    result = _build(project_dir, report_dir, tmp_path)
    cards = [v for v in _visuals(result, "p01_overview") if v["visual"]["visualType"] == "cardVisual"]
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
    cards = [v for v in _visuals(result, "p01_overview") if v["visual"]["visualType"] == "cardVisual"]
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


def test_card_values_in_millions_always_abbreviate(project_dir):
    from spotultra.core.report import pbir

    fit = settings.report_template(catalog_roots.catalog_root())["layout"]["fit"]
    assert pbir.display_units("$16,235,881", 600, 20.0, fit) == ("1000000", 1)
    assert pbir.display_units("$36,241", 296, 20.0, fit) == ("0", None)
    assert pbir.display_units("32.0%", 100, 20.0, fit) == ("0", None)
    assert pbir.display_units("$16,235,881", 600, 20.0, {**fit, "units": {**fit["units"], "currency_min_digits": 9}}) == ("0", None)
    assert pbir.display_units("€16,235,881", 600, 20.0, {**fit, "units": {**fit["units"], "currency_marker": "€"}}) == ("1000000", 1)
    assert pbir.label_chars(176, 11.0, fit) == 19 and pbir.label_chars(176, 11.0, {**fit, "inner": 0}) == 24


def test_slicer_default_and_reference_line(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    text = path.read_text().replace("'Customer[Segment] \"Segment\"']", "'Customer[Segment] \"Segment\" = A']")
    text = text.replace("        sort: Revenue desc\n", "        sort: Revenue desc\n        reference: Revenue\n", 1)
    path.write_text(text)
    result = _build(project_dir, report_dir, tmp_path)
    visuals = _visuals(result, "p01_overview")
    slicers = [v for v in visuals if v["visual"]["visualType"] == "slicer" and "general" in v["visual"]["objects"]]
    assert len(slicers) == 1
    held = slicers[0]["visual"]["objects"]["general"][0]["properties"]["filter"]
    assert list(held) == ["filter"] and set(held["filter"]) == {"Version", "From", "Where"}
    condition = held["filter"]["Where"][0]["Condition"]["In"]
    assert condition["Values"] == [[{"Literal": {"Value": "'A'"}}]]
    assert condition["Expressions"][0]["Column"]["Property"] == "Segment"
    for slicer in (v for v in visuals if v["visual"]["visualType"] == "slicer"):
        [card] = slicer["filterConfig"]["filters"]
        assert card == {
            "name": f"{slicer['name']}_slicer",
            "field": slicer["visual"]["query"]["queryState"]["Values"]["projections"][0]["field"],
            "type": "Categorical",
        }
    assert report_query.slicer_defaults(result["folder"]) == 1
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


def test_report_build_preserves_previous_on_error(project_dir, report_dir, tmp_path):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = writer.load(report_dir / "report.yaml")
    library = settings.report_template(catalog_roots.catalog_root())
    out = tmp_path / "build"
    folder = writer.write(spec, model, out, library, "test")["folder"]
    before = {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    with pytest.raises(SpecError, match="unknown key"):
        writer.write({**spec, "pages": [{"name": "Bad", "unsupported": True}]}, model, out, library, "test")
    assert {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before


def test_multiple_drillthrough_pages_have_stable_report_wide_unique_binding_names(project_dir, report_dir, tmp_path):
    path = report_dir / "report.yaml"
    spec = yaml.safe_load(path.read_text())
    detail = spec["pages"][-1]
    spec["pages"].extend([{**detail, "name": "Customer Detail"}, {**detail, "name": "Product Detail"}])
    path.write_text(yaml.safe_dump(spec, sort_keys=False))

    def bindings():
        built = _build(project_dir, report_dir, tmp_path)
        pages = published_tree(built["folder"], tmp_path) / "definition" / "pages"
        return [json.loads(p.read_text())["pageBinding"] for p in sorted(pages.glob("*/page.json")) if "pageBinding" in json.loads(p.read_text())]

    first = bindings()
    assert len(first) == 3 and len({binding["name"] for binding in first}) == 3
    assert all(binding["type"] == "Drillthrough" and len(binding["parameters"]) == 1 for binding in first)
    assert len({binding["parameters"][0]["name"] for binding in first}) == 3
    assert first == bindings()
