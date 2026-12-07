import json

from pbip_test_support import published_tree
from PIL import Image
from visual_test_support import staged_slicer, staged_text, template_rules

from spotultra.commands.design.example import choices as example_choices
from spotultra.commands.design.example import palette as example_palette
from spotultra.commands.design.example.slicers import design as slicer_design
from spotultra.commands.design.example.slicers import styles as slicer_styles
from spotultra.commands.design.templates import colours as template_colours
from spotultra.commands.design.templates import from_example
from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import theme, writer
from spotultra.core.report.template import validation as template_validation

PAGE = """
name: Shop Report
pages:
  - name: Overview
    slicers: ['Customer[Segment] tiles "Segment"', 'Customer[Segment] dropdown "Again"']
    figures: [Revenue]
"""


def _slicers(project_dir, report_dir, tmp_path) -> dict:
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
    found = {}
    for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json"):
        visual = json.loads(path.read_text())["visual"]
        if "licer" in visual["visualType"]:
            found[visual["visualType"]] = visual
    return found


def test_a_tile_slicer_is_a_button_slicer_styled_by_state_from_the_theme(project_dir, report_dir, tmp_path):
    found = _slicers(project_dir, report_dir, tmp_path)
    tiles, colours = found["advancedSlicerVisual"], catalog_packaged.shipped_report_template()["theme"]["colors"]
    fills = {
        entry["selector"]["id"]: entry["properties"]["fillColor"]["solid"]["color"]["expr"]["Literal"]["Value"] for entry in tiles["objects"]["fillCustom"]
    }

    assert fills == {"default": f"'{colours['panel']}'", "selected": f"'{colours['accent']}'"}
    assert "data" not in tiles["objects"] and "header" not in tiles["objects"]
    assert tiles["visualContainerObjects"]["title"][0]["properties"]["text"]["expr"]["Literal"]["Value"] == "'Segment'"
    assert found["slicer"]["objects"]["data"][0]["properties"]["mode"]["expr"]["Literal"]["Value"] == "'Dropdown'"
    assert found["slicer"]["objects"]["header"][0]["properties"]["text"]["expr"]["Literal"]["Value"] == "'Again'"


def test_a_slicer_mode_names_a_mode_or_a_visual_not_both():
    shipped = catalog_packaged.shipped_report_template()

    def problems(mode) -> list[str]:
        rules = theme.merged(shipped["rules"], {"slicers": {"modes": {"odd": mode}}})
        return [text for kind, text in template_validation.template_problems({**shipped, "rules": rules}) if kind == "rules"]

    assert problems({"visual": "advancedSlicerVisual", "container": {}}) == []
    assert problems({"mode": "Basic", "visual": "advancedSlicerVisual"}) != []
    assert problems({"mode": "Basic", "container": {}}) != []


def test_the_tile_row_of_an_example_gives_the_columns_and_the_gap():
    tiles = [{"box": [20 + 70 * index, 60, 80 + 70 * index, 100], "fill": "#FFFFFF", "outline": "#C8C8C8"} for index in range(3)]
    chosen = {"box": [230, 60, 290, 100], "fill": "#5882FB"}
    title = {"box": [20, 20, 90, 40], "fill": "#FFFFFF", "ink": "#333333"}
    panel = {"box": [10, 10, 590, 110], "fill": "#FFFFFF", "parts": [title, *tiles, chosen]}

    assert slicer_design.tile_layout(panel) == {"rows": 1, "gap": 10, "columns": 8}
    assert slicer_design.tile_layout({"box": [0, 0, 100, 40], "fill": "#FFFFFF", "parts": [title]}) is None


def _filled_slicer(box, colour):
    design = staged_slicer(box, "dropdown")
    design["header"] = staged_text(box)
    entry = {"status": "captured", "elements": [{"items": [{"box": box}]}], "design": [design]}
    return slicer_styles.materialize(entry, Image.new("RGB", (box[2], box[3]), colour), {"dropdown": "Dropdown"})


def test_a_template_takes_the_fill_its_examples_slicers_show(catalog_root):

    folder = catalog_records.report_template_dir(catalog_root)
    before = catalog_content.read_report_template(folder)["styles"]["slicer"]
    box = [24, 32, 400, 80]
    found = {
        "example": "x",
        "size": (1280, 720),
        "colour": "#F2F3F7",
        "background": None,
        "regions": {"slicer": [tuple(box)], "visual": [(24, 100, 600, 400)]},
        "slicers": _filled_slicer(box, "#F2F3F7"),
        "navigation": None,
        "palette": [],
        "text_runs": {},
    }
    from_example.arrange(folder, found)
    held = catalog_content.read_report_template(folder)
    styled = next(slot["slicer"] for slot in held["layout"]["slots"] if slot["role"] == "slicer")

    assert held["styles"]["slicer"] == before
    assert styled["mode"] == "dropdown"
    assert styled["container"]["background"] == [{"properties": {"show": True, "color": {"solid": "#F2F3F7"}, "transparency": 0}}]
    assert styled["objects"]["header"][0]["properties"]["background"] == {"solid": "#F2F3F7"}
    assert styled["objects"]["items"][0]["properties"]["background"] == {"solid": "#F2F3F7"}
    assert before["container"]["title"] and before["container"]["padding"]


def test_a_template_takes_its_examples_background_image_as_the_page_background(catalog_root, tmp_path):

    folder = catalog_records.report_template_dir(catalog_root)
    shared = tmp_path / "canvas-background.png"
    Image.new("RGB", (1280, 720), (243, 243, 247)).save(shared)
    found = {
        "example": "x",
        "size": (1280, 720),
        "colour": "#F3F3F7",
        "background": shared.name,
        "assets": {shared.name: shared.read_bytes()},
        "regions": {"visual": [(24, 100, 600, 400)]},
        "slicers": [],
        "navigation": None,
        "palette": [],
        "text_runs": {},
    }
    from_example.arrange(folder, found)
    held = catalog_content.read_report_template(folder)

    assert held["layout"]["canvas"]["background"]["image"] == "canvas-background.png"
    assert (folder / catalog_layout.ASSETS_DIR / "canvas-background.png").read_bytes() == shared.read_bytes()

    from_example.arrange(folder, {**found, "background": None, "colour": "#FFFFFF"})
    held = catalog_content.read_report_template(folder)
    assert held["layout"]["canvas"]["background"]["image"] == "none"
    assert held["theme"]["colors"]["canvas"] == "#FFFFFF"


def test_several_navigation_slots_are_separate_buttons_one_for_each_page(project_dir, report_dir, tmp_path):
    held = [{"role": "title", "x": 200, "y": 0, "width": 400, "height": 60}]
    held += [{"role": "navigation", "x": 24, "y": 100 + 50 * index, "width": 150, "height": 40} for index in range(3)]
    held += [{"role": "figure", "x": 200, "y": 100, "width": 300, "height": 100}, {"role": "visual", "x": 200, "y": 220, "width": 600, "height": 300}]
    settings.set_values(catalog_records.report_template_dir(catalog_roots.catalog_root()), {"layout": {"slots": held}})
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    (report_dir / "report.yaml").write_text("name: Shop Report\npages:\n  - name: Overview\n    figures: [Revenue]\n  - name: More\n    figures: [Orders]\n")
    template = settings.report_template(catalog_roots.catalog_root())
    built = writer.write(
        writer.load(report_dir / "report.yaml"), model, tmp_path / "out", template, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111"
    )
    first = sorted(published_tree(built["folder"], tmp_path).glob("definition/pages/*"))[0]
    found = [json.loads(path.read_text()) for path in first.glob("visuals/*/visual.json")]
    buttons = sorted((visual for visual in found if visual["visual"]["visualType"] == "actionButton"), key=lambda visual: visual["position"]["y"])
    links = [visual["visual"]["visualContainerObjects"]["visualLink"][0]["properties"] for visual in buttons]
    words = [next(e for e in visual["visual"]["objects"]["text"] if "selector" in e)["properties"]["text"]["expr"]["Literal"]["Value"] for visual in buttons]

    assert not any(visual["visual"]["visualType"] == "pageNavigator" for visual in found)
    assert [(visual["position"]["x"], visual["position"]["y"]) for visual in buttons] == [(24, 100), (24, 150)] and words == ["'Overview'", "'More'"]
    assert all(link["type"]["expr"]["Literal"]["Value"] == "'PageNavigation'" for link in links)
    assert len({link["navigationSection"]["expr"]["Literal"]["Value"] for link in links}) == 2
    assert buttons[0]["visual"]["objects"]["fill"] != buttons[1]["visual"]["objects"]["fill"]


def test_navigation_suggestions_are_confirmed_before_their_looks_are_used():
    rail = [{"box": [0, 100 + 60 * index, 180, 140 + 60 * index], "fill": "#9798A1", "around": "#9798A1", "ink": "#2B2B2E"} for index in range(3)]
    chosen = {"box": [0, 40, 180, 80], "fill": "#F3F3F7", "around": "#9798A1", "ink": "#3862F6"}

    entry = {"status": "captured", "elements": [{"items": [chosen, *rail]}]}
    suggestion = example_choices.suggest(entry, "navigation", {})
    assert suggestion["value"] == {"normal": rail[0]["box"], "selected": chosen["box"]}
    assert suggestion["uncertainties"] and "design" not in entry
    entry["design"] = example_choices.validate(entry, "navigation", suggestion["value"], {})

    assert example_choices.navigation(entry) == {
        "normal": {"fill": "#9798A1", "plain": True, "ink": "#2B2B2E", "outline": None},
        "selected": {"fill": "#F3F3F7", "plain": False, "ink": "#3862F6", "outline": None},
    }
    assert example_choices.suggest({"elements": [{"items": rail[:2]}]}, "navigation", {})["value"]["selected"] is None
    assert example_choices.suggest({"elements": []}, "navigation", {})["value"] == {"normal": None, "selected": None}


def test_navigation_suggestions_compare_fill_before_text_and_use_the_client_choice():
    filled = [
        {"box": [36, 343 + 100 * index, 96, 401 + 100 * index], "fill": "#30577B", "around": "#A7C2DB", "ink": ink}
        for index, ink in enumerate(("#CEE4F8", "#FEFFFF"))
    ]
    chosen = {"box": [36, 241, 96, 301], "fill": "#F5FAFE", "around": "#DEEFFF", "ink": "#5C7D9C"}
    entry = {"status": "captured", "elements": [{"items": [chosen, *filled]}]}
    suggestion = example_choices.suggest(entry, "navigation", {})
    assert suggestion["value"] == {"normal": filled[0]["box"], "selected": chosen["box"]}
    entry["design"] = example_choices.validate(entry, "navigation", suggestion["value"], {})
    found = example_choices.navigation(entry)

    assert found["normal"] == {"fill": "#30577B", "plain": False, "ink": "#CEE4F8", "outline": None}
    assert found["selected"] == {"fill": "#F5FAFE", "plain": False, "ink": "#5C7D9C", "outline": None}


def test_a_template_takes_the_navigation_look_and_page_buttons_are_drawn_with_it(project_dir, report_dir, tmp_path):

    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
    states = {
        "normal": {"fill": "#9798A1", "plain": True, "ink": "#2B2B2E", "outline": None},
        "selected": {"fill": "#F3F3F7", "plain": False, "ink": "#3862F6", "outline": None},
    }
    regions = {
        "navigation": [(24, 100 + 50 * index, 174, 140 + 50 * index) for index in range(3)],
        "slicer": [(200, 40, 500, 80)],
        "figure": [(200, 100, 500, 200)],
        "visual": [(200, 220, 800, 520)],
    }
    found = {
        "example": "x",
        "size": (1280, 720),
        "colour": "#F3F3F7",
        "background": None,
        "regions": regions,
        "slicers": _filled_slicer([200, 40, 500, 80], "#FEFFFF"),
        "navigation": states,
        "palette": ["#4074A3", "#30577B"],
        "text_runs": {"page_title": {"color": "#FEFFFF"}},
    }
    from_example.arrange(folder, found)
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    (report_dir / "report.yaml").write_text("name: Shop Report\npages:\n  - name: Overview\n    figures: [Revenue]\n  - name: More\n    figures: [Orders]\n")
    template = settings.report_template(catalog_roots.catalog_root())
    built = writer.write(
        writer.load(report_dir / "report.yaml"), model, tmp_path / "out", template, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111"
    )
    first = sorted(published_tree(built["folder"], tmp_path).glob("definition/pages/*"))[0]
    found = [json.loads(path.read_text())["visual"] for path in first.glob("visuals/*/visual.json")]
    buttons = {
        next(e for e in v["objects"]["text"] if "selector" in e)["properties"]["text"]["expr"]["Literal"]["Value"]: v
        for v in found
        if v["visualType"] == "actionButton"
    }

    def state(visual, key):
        return {e["selector"]["id"]: e["properties"] for e in visual["objects"][key] if "selector" in e}

    def colour(properties, key):
        return properties[key]["solid"]["color"]["expr"]["Literal"]["Value"]

    assert template["theme"]["data_colors"] == ["#4074A3", "#30577B"]
    shipped = catalog_packaged.shipped_report_template()["theme"]["colors"]
    colours = template["theme"]["colors"]
    assert colours["accent"] == colours["heatmap_high"] != shipped["accent"] and colours["databar_positive"] != shipped["databar_positive"]
    assert template_colours.contrast(colours["accent_dark"], colours["panel"]) >= template_colours.contrast(shipped["accent_dark"], shipped["panel"])
    assert template_colours.contrast(colours["databar_positive"], colours["ink"]) >= template_colours.contrast(shipped["databar_positive"], shipped["ink"])
    assert template["theme"]["colors"]["value_low"] not in (shipped["value_low"], "#4074A3") and template["theme"]["colors"]["ink"] == shipped["ink"]
    assert template["theme"]["colors"]["canvas"] == "#F3F3F7"
    assert template["styles"]["text_runs"]["page_title"]["color"] == "#FEFFFF" and template["styles"]["text_runs"]["page_title"]["fontSize"]
    slicer = next(slot["slicer"] for slot in template["layout"]["slots"] if slot["role"] == "slicer")
    assert slicer["container"]["background"][0]["properties"]["color"] == {"solid": "#FEFFFF"}
    here, there = buttons["'Overview'"], buttons["'More'"]
    assert (
        colour(state(here, "fill")["default"], "fillColor") == "'#F3F3F7'"
        and state(here, "fill")["default"]["transparency"]["expr"]["Literal"]["Value"] == "0D"
    )
    assert colour(state(here, "text")["default"], "fontColor") == "'#3862F6'" and "selected" not in state(here, "fill")
    assert (
        colour(state(there, "text")["default"], "fontColor") == "'#2B2B2E'"
        and state(there, "fill")["default"]["transparency"]["expr"]["Literal"]["Value"] == "100D"
    )


def test_an_unfilled_navigation_slot_is_outlined_in_the_navigation_look(project_dir, report_dir, tmp_path):
    held = [{"role": "navigation", "x": 24, "y": 100 + 50 * index, "width": 150, "height": 40} for index in range(3)]
    held += [{"role": "figure", "x": 200, "y": 100, "width": 300, "height": 100}]
    settings.set_values(catalog_records.report_template_dir(catalog_roots.catalog_root()), {"layout": {"slots": held}})
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    (report_dir / "report.yaml").write_text("name: Shop Report\npages:\n  - name: Overview\n    figures: [Revenue]\n  - name: More\n    figures: [Orders]\n")
    template = settings.report_template(catalog_roots.catalog_root())
    built = writer.write(
        writer.load(report_dir / "report.yaml"),
        model,
        tmp_path / "out",
        template,
        "powerbi://example/Test",
        "11111111-1111-1111-1111-111111111111",
        outline=True,
    )
    first = sorted(published_tree(built["folder"], tmp_path).glob("definition/pages/*"))[0]
    buttons = sorted(
        (json.loads(path.read_text()) for path in first.glob("visuals/*/visual.json") if "actionButton" in path.read_text()),
        key=lambda visual: visual["position"]["y"],
    )
    spare, other = buttons[2]["visual"], buttons[1]["visual"]

    assert len(buttons) == 3 and "visualLink" not in spare["visualContainerObjects"] and "visualLink" in other["visualContainerObjects"]
    assert [entry for entry in spare["objects"]["fill"]] == [entry for entry in other["objects"]["fill"]]


def test_the_palette_of_an_example_is_its_charts_solid_colours_largest_first():
    small = {"box": [0, 0, 100, 100], "marks": [{"colour": "#D9A400", "share": 0.5}, {"colour": "#4074A3", "share": 0.5}]}
    large = {"box": [0, 0, 400, 300], "marks": [{"colour": "#4375A6", "share": 0.6}, {"colour": "#30577B", "share": 0.4}]}

    assert example_palette.measured([small, large]) == ["#4375A6", "#30577B", "#D9A400"]
    assert example_palette.measured([{"box": [0, 0, 10, 10], "marks": []}]) == []


def test_a_theme_colour_tied_to_the_first_data_colour_follows_its_replacement():

    assert template_colours.mixed("#1B8CF5", "#1B8CF5", "#41607e") == "#41607E"
    assert template_colours.mixed("#CDE6FD", "#1B8CF5", "#41607E") == "#D7DDE4"
    assert template_colours.mixed("#111318", "#1B8CF5", "#41607E") == "#111318"
    assert template_colours.mixed("#F28C28", "#1B8CF5", "#41607E") == "#F28C28"


def test_a_followed_colour_is_never_less_readable_than_the_shipped_colour_it_replaces():

    dark, shipped, ink, panel = "#41607E", "#1B8CF5", "#111318", "#FFFFFF"
    kept = template_colours.readable(dark, shipped, [ink, panel])

    assert template_colours.contrast(dark, ink) < template_colours.contrast(shipped, ink) <= template_colours.contrast(kept, ink)
    assert template_colours.readable("#9BC0E8", shipped, [ink, panel]) == "#9BC0E8"
    assert template_colours.contrast(template_colours.readable("#D7DDE4", "#CDE6FD", [ink, panel]), ink) >= template_colours.contrast("#CDE6FD", ink)
    assert template_colours.contrast(template_colours.readable("#9BC0E8", "#0B5CAD", [ink, panel]), panel) >= template_colours.contrast("#0B5CAD", panel)
    assert round(template_colours.contrast("#000000", "#FFFFFF")) == 21


def test_applying_another_example_moves_the_followed_colours_again_and_leaves_hand_set_ones(catalog_root, monkeypatch):

    folder = catalog_records.report_template_dir(catalog_root)
    baseline = settings.palette_baseline(catalog_root)["colors"]
    monkeypatch.setenv("SPOTULTRA_DATA_ROOT", str(catalog_root / "absent-package-data"))
    found = {
        "example": "x",
        "size": (1280, 720),
        "colour": None,
        "background": None,
        "regions": {"visual": [(24, 100, 600, 400)]},
        "slicers": [],
        "navigation": None,
        "text_runs": {},
        "palette": ["#41607E"],
    }
    from_example.arrange(folder, found)
    first = catalog_content.read_report_template(folder)["theme"]["colors"]
    settings.set_values(folder, {"theme": {"colors": {"heatmap_high": "#AA3377"}}})
    from_example.arrange(folder, {**found, "palette": ["#2E7D5B"]})
    second = catalog_content.read_report_template(folder)["theme"]["colors"]

    assert first["databar_positive"] != second["databar_positive"] and first["accent"] != second["accent"] and first["accent_dark"] != second["accent_dark"]
    assert second["heatmap_high"] == "#AA3377" and second["ink"] == first["ink"]
    assert (
        template_colours.contrast(second["databar_positive"], second["ink"]) >= template_colours.contrast(baseline["databar_positive"], baseline["ink"]) - 0.05
    )
