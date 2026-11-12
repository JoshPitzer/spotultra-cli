import json
from pathlib import Path

import pytest
from conftest import template_rules

from spotultra.core import settings
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.report import regions, theme, writer
from spotultra.core.report.template import validation as template_validation
from spotultra.errors import SpecError


def _build(project_dir, report_dir, tmp_path, layout: dict, page_text: str | None = None):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    if page_text is not None:
        (report_dir / "report.yaml").write_text(page_text)
    spec = writer.load(report_dir / "report.yaml")
    root = catalog_roots.root_of(project_dir)
    settings.set_values(catalog_records.report_template_dir(root), {"layout": layout})
    return writer.write(spec, model, tmp_path / "out", settings.report_template(project_dir), "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")


def _visuals(result: dict, page: str) -> list[dict]:
    out = []
    for path in sorted((Path(result["folder"]) / "definition" / "pages" / page / "visuals").glob("*/visual.json")):
        data = json.loads(path.read_text())
        out.append({"type": data["visual"]["visualType"], "name": path.parent.name, **data["position"]})
    return out


def _visual(result: dict, page: str, name: str) -> dict:
    return json.loads((Path(result["folder"]) / "definition" / "pages" / page / "visuals" / name / "visual.json").read_text())


def _problems(layout: dict) -> list[str]:
    shipped = catalog_packaged.shipped_report_template()
    return [p for kind, p in template_validation.template_problems({**shipped, "layout": theme.merged(shipped["layout"], layout)}) if kind == "layout"]


def test_the_layout_is_validated_by_name():
    shipped = catalog_packaged.shipped_report_template()
    assert template_validation.template_problems(shipped) == []
    assert _problems({"regions": {"header": {"side": "sideways"}}}) == ["`regions.header.side` must be one of top, bottom"]
    assert _problems({"regions": {"figures": {"style": "tiles"}}}) == ["`regions.figures.style` must be one of panels, strip"]
    assert _problems({"regions": {"slicers": {"overflow": "scroll", "fill": "yes"}}}) == [
        "`regions.slicers.overflow` must be one of wrap, refuse",
        "`regions.slicers.fill` must be true or false",
    ]
    assert _problems({"regions": {"header": {"right": ["slicers", "clock"]}}}) == [
        "`regions.header.right`: `clock` is not a word the writer places (title, logo, company, navigation, slicers, banner, open, back)"
    ]
    assert _problems({"regions": {"footer": {"left": ["banner", "title"]}}}) == [
        "`regions.footer.left`: `title` is already placed in header",
    ]
    assert _problems({"regions": {"header": {"left": ["title", "banner"]}, "footer": {"left": []}}}) == [
        "`regions.header` holds two of title, banner, which both take the width the other items leave; keep one"
    ]
    assert _problems({"regions": {"header": {"capacity": 0}}}) == [
        "`regions.header.capacity` must be a whole number above zero: how many slicers the header holds"
    ]
    assert _problems({"order": ["header", "figures"]}) == [
        "`order` must list each of header, headline, figures, slicers, footer once: the order the regions are carved from the canvas"
    ]
    assert _problems({"regions": {"slicers": "none"}}) == [
        "`regions.header` lists slicers, which take their width and height from the slicers region, and it is none"
    ]
    assert _problems({"regions": {"header": {"right": []}, "slicers": "none", "footer": "none", "headline": "none", "figures": "none"}}) == []
    assert _problems({"regions": {"body": "none"}}) == ["`regions.body` must be a mapping"]
    assert _problems({"regions": {"header": {"background": "grey"}}}) == [
        "`regions.header.background` must be none, a colour such as #E9EDF3 or a slot such as {{colors.band}}"
    ]
    assert _problems({"regions": {"header": {"background": "{{colors.nope}}"}}}) == ["regions.header.background: slot {{colors.nope}} names no theme value"]
    assert _problems({"regions": {"header": {"background": "{{fonts.grid}}"}}}) == ["regions.header.background: `{{fonts.grid}}` is not a colour"]
    assert _problems({"regions": {"body": {"row_fill_min": 2}}}) == ["`regions.body.row_fill_min` must be between 0 and 1"]
    assert _problems({"regions": {"figures": {"min_width": 0}}}) == ["`regions.figures.min_width` must be above zero"]
    assert "navigation" in theme.STYLE_KINDS and "band" in theme.STYLE_KINDS and set(regions.REGION_KEYS) == set(regions.REGION_NAMES)


def test_slicers_sit_in_the_header_within_its_capacity_and_in_their_region_beyond_it(project_dir, report_dir, tmp_path):
    header = _build(project_dir, report_dir, tmp_path / "header", {"regions": {"header": {"capacity": 3}}})
    page = _visuals(header, "p01_overview")
    slicers = [v for v in page if v["type"] == "slicer"]
    title = next(v for v in page if v["type"] == "textbox")
    assert len(slicers) == 2 and all(v["y"] < title["y"] + 80 for v in slicers) and all(v["width"] == 200 for v in slicers)
    region = _build(project_dir, report_dir, tmp_path / "region", {"regions": {"header": {"capacity": 1}}})
    page = _visuals(region, "p01_overview")
    slicers = [v for v in page if v["type"] == "slicer"]
    title = next(v for v in page if v["type"] == "textbox")
    cards = [v for v in page if v["type"] == "cardVisual" and v["y"] < 600]
    assert len(slicers) == 2 and all(v["y"] >= title["y"] + 80 for v in slicers) and all(c["y"] < v["y"] for v in slicers for c in cards)
    assert slicers[0]["x"] == 24 and slicers[1]["x"] + slicers[1]["width"] == 1256 and slicers[0]["width"] + slicers[1]["width"] + 16 == 1232
    fixed = _build(project_dir, report_dir, tmp_path / "fixed", {"regions": {"header": {"right": []}, "slicers": {"fill": False}}})
    slicers = [v for v in _visuals(fixed, "p01_overview") if v["type"] == "slicer"]
    assert [(v["x"], v["width"]) for v in slicers] == [(24, 200), (240, 200)]
    with pytest.raises(SpecError, match=r"2 slicers and the template's slicers region holds 1 on one line and does not wrap"):
        _build(project_dir, report_dir, tmp_path / "refused", {"regions": {"slicers": {"width": 1000, "overflow": "refuse"}}})
    wrapped = _build(project_dir, report_dir, tmp_path / "wrapped", {"regions": {"slicers": {"width": 1000, "overflow": "wrap", "fill": True}}})
    slicers = [v for v in _visuals(wrapped, "p01_overview") if v["type"] == "slicer"]
    assert slicers[0]["y"] + 64 + 16 == slicers[1]["y"] and all(v["width"] == 1232 for v in slicers)
    with pytest.raises(SpecError, match=r"2 slicers, and the template's layout places none in the header or the footer and has no slicers region"):
        _build(project_dir, report_dir, tmp_path / "nowhere", {"regions": {"header": {"right": []}, "slicers": "none"}})


def test_navigation_sits_where_the_header_lists_it_and_narrows_the_title(project_dir, report_dir, tmp_path):
    result = _build(project_dir, report_dir, tmp_path / "nav", {"regions": {"header": {"left": ["title"], "right": ["navigation"]}}})
    page = _visuals(result, "p01_overview")
    navigator = next(v for v in page if v["type"] == "pageNavigator")
    title = next(v for v in page if v["type"] == "textbox")
    assert navigator["x"] + navigator["width"] == 1280 - 24 and navigator["y"] == 8 + (80 - 40) // 2 and navigator["height"] == 40
    assert title["x"] + title["width"] == navigator["x"] - 16 and navigator["width"] == 232
    objects = _visual(result, "p01_overview", navigator["name"])["visual"]["objects"]
    assert {"text", "fill", "outline", "shape"} <= set(objects) and any(e.get("selector") == {"id": "selected"} for e in objects["fill"])
    assert len([v for v in page if v["type"] == "pageNavigator"]) == 1
    left = _build(project_dir, report_dir, tmp_path / "left", {"regions": {"header": {"left": ["navigation", "title"], "right": ["slicers"]}}})
    page = _visuals(left, "p01_overview")
    navigator = next(v for v in page if v["type"] == "pageNavigator")
    title = next(v for v in page if v["type"] == "textbox")
    slicers = [v for v in page if v["type"] == "slicer"]
    assert navigator["x"] == 24 and title["x"] == navigator["x"] + navigator["width"] + 16 and title["x"] + title["width"] == slicers[0]["x"] - 16


def test_figures_as_a_strip_render_a_plain_cards_row_as_one_card(project_dir, report_dir, tmp_path):
    panels = _build(project_dir, report_dir, tmp_path / "panels", {"regions": {"figures": {"style": "panels"}}})
    assert len([v for v in _visuals(panels, "p01_overview") if v["type"] == "cardVisual" and v["y"] < 600]) == 2
    strip = _build(project_dir, report_dir, tmp_path / "strip", {"regions": {"figures": {"style": "strip"}}})
    cards = [v for v in _visuals(strip, "p01_overview") if v["type"] == "cardVisual" and v["y"] < 600]
    assert len(cards) == 1 and cards[0]["width"] == 1280 - 2 * 24
    assert len(_visual(strip, "p01_overview", cards[0]["name"])["visual"]["query"]["queryState"]["Data"]["projections"]) == 2
    text = (
        (report_dir / "report.yaml").read_text().replace("figures: [Revenue, {Orders: Order count}]", "figures: [{Revenue: Revenue, with: [Orders]}, Orders]")
    )
    labelled = _build(project_dir, report_dir, tmp_path / "labelled", {"regions": {"figures": {"style": "strip"}}}, text)
    assert len([v for v in _visuals(labelled, "p01_overview") if v["type"] == "cardVisual" and v["y"] < 600]) == 2
    text = text.replace("figures: [{Revenue: Revenue, with: [Orders]}, Orders]", "figures: [Revenue]")
    single = _build(project_dir, report_dir, tmp_path / "single", {"regions": {"figures": {"style": "strip"}}}, text)
    cards = [v for v in _visuals(single, "p01_overview") if v["type"] == "cardVisual" and v["y"] < 600]
    assert len(cards) == 1 and len(_visual(single, "p01_overview", cards[0]["name"])["visual"]["query"]["queryState"]["Data"]["projections"]) == 1


def test_a_region_background_draws_a_band_behind_its_contents(project_dir, report_dir, tmp_path):
    plain = _build(project_dir, report_dir, tmp_path / "plain", {"regions": {"header": {"capacity": 1}}})
    assert not [v for v in _visuals(plain, "p01_overview") if v["type"] == "shape"]
    banded = _build(
        project_dir,
        report_dir,
        tmp_path / "banded",
        {"regions": {"header": {"capacity": 1}, "slicers": {"background": "{{colors.slicer_band}}", "padding": 12}}},
    )
    page = _visuals(banded, "p01_overview")
    band = next(v for v in page if v["type"] == "shape")
    slicers = [v for v in page if v["type"] == "slicer"]
    assert band["x"] == 24 and band["width"] == 1232 and band["y"] == slicers[0]["y"] - 12 and band["height"] == 64 + 2 * 12
    assert slicers[0]["x"] == 36 and slicers[-1]["x"] + slicers[-1]["width"] == 1256 - 12
    assert page.index(band) < page.index(slicers[0]) and band["z"] < slicers[0]["z"]
    fill = _visual(banded, "p01_overview", band["name"])["visual"]["objects"]["fill"]
    assert "#E9EDF3" in json.dumps(fill[1]["properties"]["fillColor"]) and fill[1]["selector"] == {"id": "default"}
    header = _build(project_dir, report_dir, tmp_path / "header", {"regions": {"header": {"background": "#102030", "padding": 8}}})
    page = _visuals(header, "p01_overview")
    band = next(v for v in page if v["type"] == "shape")
    title = next(v for v in page if v["type"] == "textbox")
    assert band["y"] == 8 and band["height"] == 96 and title["y"] == 16 and title["x"] == 32 and title["height"] == 80
    assert "#102030" in json.dumps(_visual(header, "p01_overview", band["name"])["visual"]["objects"]["fill"])


def test_regions_are_carved_in_their_order_and_only_when_they_have_content(project_dir, report_dir, tmp_path):
    original = (report_dir / "report.yaml").read_text()
    text = original.replace("  - name: Overview\n", "  - name: Overview\n    headline: Revenue\n", 1)
    result = _build(project_dir, report_dir, tmp_path / "order", {"regions": {"header": {"capacity": 1}}}, text)
    page = _visuals(result, "p01_overview")
    headline = next(v for v in page if v["type"] == "cardVisual" and v["height"] == 40)
    cards = [v for v in page if v["type"] == "cardVisual" and v["height"] == 88]
    slicers = [v for v in page if v["type"] == "slicer"]
    bar = next(v for v in page if v["type"] == "clusteredBarChart")
    banner = next(v for v in page if v["type"] == "cardVisual" and v["y"] > 600)
    assert headline["y"] == 104 and cards[0]["y"] == headline["y"] + 40 + 16 and slicers[0]["y"] == cards[0]["y"] + 88 + 16
    assert bar["y"] == slicers[0]["y"] + 64 + 16 and bar["y"] + bar["height"] == banner["y"] - 16 and banner["y"] + 40 == 720 - 24
    without = _build(project_dir, report_dir, tmp_path / "without", {"regions": {"header": {"capacity": 1}}}, original)
    page = _visuals(without, "p01_overview")
    assert next(v for v in page if v["type"] == "cardVisual" and v["height"] == 88)["y"] == 104
    reordered = _build(project_dir, report_dir, tmp_path / "reordered", {"order": ["header", "slicers", "figures", "headline", "footer"]}, text)
    page = _visuals(reordered, "p01_overview")
    slicers = [v for v in page if v["type"] == "slicer"]
    cards = [v for v in page if v["type"] == "cardVisual" and v["height"] == 88]
    headline = next(v for v in page if v["type"] == "cardVisual" and v["height"] == 40)
    assert slicers[0]["y"] == 104 and cards[0]["y"] == 104 + 64 + 16 and headline["y"] == cards[0]["y"] + 88 + 16
    bottom = _build(
        project_dir,
        report_dir,
        tmp_path / "bottom",
        {"order": ["header", "headline", "figures", "slicers", "footer"], "regions": {"header": {"capacity": 1}, "slicers": {"side": "bottom"}}},
    )
    page = _visuals(bottom, "p01_overview")
    slicers = [v for v in page if v["type"] == "slicer"]
    banner = max((v for v in page if v["type"] == "cardVisual"), key=lambda v: v["y"])
    assert slicers[0]["y"] + 64 == 720 - 24 and banner["y"] + 40 + 16 == slicers[0]["y"]
    no_footer = _build(project_dir, report_dir, tmp_path / "nofooter", {"regions": {"footer": "none", "slicers": {"side": "top"}}})
    page = _visuals(no_footer, "p01_overview")
    assert not [v for v in page if v["y"] > 600] and max(v["y"] + v["height"] for v in page) == 720 - 24
