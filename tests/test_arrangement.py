import json
from pathlib import Path

import pytest
from conftest import template_rules

from spotultra.core import catalog, settings
from spotultra.core.model import spec as model_spec
from spotultra.core.report import theme, writer
from spotultra.errors import SpecError


def _build(project_dir, report_dir, tmp_path, arrangement: dict, page_text: str | None = None):
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    if page_text is not None:
        (report_dir / "report.yaml").write_text(page_text)
    spec = writer.load(report_dir / "report.yaml")
    root = catalog.root_of(project_dir)
    settings.set_values(catalog.report_template_dir(root), {"theme": {"layout": arrangement}})
    return writer.write(spec, model, tmp_path / "out", settings.report_template(project_dir), "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")


def _visuals(result: dict, page: str) -> list[dict]:
    out = []
    for path in sorted((Path(result["folder"]) / "definition" / "pages" / page / "visuals").glob("*/visual.json")):
        data = json.loads(path.read_text())
        out.append(
            {
                "type": data["visual"]["visualType"],
                "x": data["position"]["x"],
                "y": data["position"]["y"],
                "width": data["position"]["width"],
                "name": path.parent.name,
            }
        )
    return out


def test_the_three_arrangement_words_are_validated_by_name():
    shipped = catalog.shipped_report_template()
    assert theme.template_problems(shipped) == []
    for key, words in theme.ARRANGEMENT.items():
        broken = {**shipped, "theme": {**shipped["theme"], "layout": {**shipped["theme"]["layout"], key: "sideways"}}}
        assert ("theme", f"`layout.{key}` must be one of {', '.join(words)}") in theme.template_problems(broken)
    paired = {**shipped, "theme": {**shipped["theme"], "layout": {**shipped["theme"]["layout"], "navigation": "header"}}}
    assert (
        "theme",
        "`layout.navigation` header needs `layout.slicers` row: the header band holds page buttons or slicers, not both",
    ) in theme.template_problems(paired)
    assert "navigation" in theme.STYLE_KINDS and "navigation" in shipped["styles"]


def test_slicers_row_keeps_the_slicers_as_a_band_under_the_header(project_dir, report_dir, tmp_path):
    header = _build(project_dir, report_dir, tmp_path / "header", {"slicers": "header"})
    page = _visuals(header, "p01_overview")
    slicers = [v for v in page if v["type"] == "slicer"]
    title = next(v for v in page if v["type"] == "textbox")
    assert len(slicers) == 2 and all(v["y"] < title["y"] + 80 for v in slicers)
    row = _build(project_dir, report_dir, tmp_path / "row", {"slicers": "row"})
    page = _visuals(row, "p01_overview")
    slicers = [v for v in page if v["type"] == "slicer"]
    title = next(v for v in page if v["type"] == "textbox")
    cards = [v for v in page if v["type"] == "cardVisual" and v["y"] < 600]
    assert len(slicers) == 2 and all(v["y"] >= title["y"] + 80 for v in slicers) and all(v["y"] < c["y"] for v in slicers for c in cards)
    assert slicers[0]["x"] == slicers[1]["x"] - slicers[1]["width"] - 16 or slicers[0]["x"] < slicers[1]["x"]


def test_navigation_header_places_a_page_navigator_at_the_right_and_narrows_the_title(project_dir, report_dir, tmp_path):
    with pytest.raises(SpecError, match=r"`layout\.navigation` header needs `layout\.slicers` row"):
        _build(project_dir, report_dir, tmp_path / "bad", {"navigation": "header"})
    result = _build(project_dir, report_dir, tmp_path / "nav", {"navigation": "header", "slicers": "row"})
    page = _visuals(result, "p01_overview")
    navigator = next(v for v in page if v["type"] == "pageNavigator")
    title = next(v for v in page if v["type"] == "textbox")
    assert navigator["x"] + navigator["width"] == 1280 - 24 and navigator["y"] < title["y"] + 80
    assert title["x"] + title["width"] <= navigator["x"] - 16
    assert navigator["width"] == 232
    visual = json.loads((Path(result["folder"]) / "definition" / "pages" / "p01_overview" / "visuals" / navigator["name"] / "visual.json").read_text())
    objects = visual["visual"]["objects"]
    assert {"text", "fill", "outline", "shape"} <= set(objects)
    assert any(e.get("selector") == {"id": "selected"} for e in objects["fill"])
    for page_name in ("p01_overview",):
        assert len([v for v in _visuals(result, page_name) if v["type"] == "pageNavigator"]) == 1


def test_cards_band_renders_a_plain_cards_row_as_one_strip(project_dir, report_dir, tmp_path):
    panels = _build(project_dir, report_dir, tmp_path / "panels", {"cards": "panels"})
    assert len([v for v in _visuals(panels, "p01_overview") if v["type"] == "cardVisual" and v["y"] < 600]) == 2
    band = _build(project_dir, report_dir, tmp_path / "band", {"cards": "band"})
    cards = [v for v in _visuals(band, "p01_overview") if v["type"] == "cardVisual" and v["y"] < 600]
    assert len(cards) == 1 and cards[0]["width"] == 1280 - 2 * 24
    visual = json.loads((Path(band["folder"]) / "definition" / "pages" / "p01_overview" / "visuals" / cards[0]["name"] / "visual.json").read_text())
    assert len(visual["visual"]["query"]["queryState"]["Data"]["projections"]) == 2
    text = (report_dir / "report.yaml").read_text().replace("cards: [Revenue, {Orders: Order count}]", "cards: [{Revenue: Revenue, with: [Orders]}, Orders]")
    labelled = _build(project_dir, report_dir, tmp_path / "labelled", {"cards": "band"}, text)
    assert len([v for v in _visuals(labelled, "p01_overview") if v["type"] == "cardVisual" and v["y"] < 600]) == 2
    text = (report_dir / "report.yaml").read_text().replace("cards: [{Revenue: Revenue, with: [Orders]}, Orders]", "cards: [Revenue]")
    single = _build(project_dir, report_dir, tmp_path / "single", {"cards": "band"}, text)
    assert len([v for v in _visuals(single, "p01_overview") if v["type"] == "cardVisual" and v["y"] < 600]) == 1
    visual = json.loads(
        (
            Path(single["folder"])
            / "definition"
            / "pages"
            / "p01_overview"
            / "visuals"
            / next(v for v in _visuals(single, "p01_overview") if v["type"] == "cardVisual" and v["y"] < 600)["name"]
            / "visual.json"
        ).read_text()
    )
    assert len(visual["visual"]["query"]["queryState"]["Data"]["projections"]) == 1


def test_slicers_row_draws_a_band_behind_the_slicers(project_dir, report_dir, tmp_path):
    header = _build(project_dir, report_dir, tmp_path / "header", {"slicers": "header"})
    assert not [v for v in _visuals(header, "p01_overview") if v["type"] == "shape"]
    row = _build(project_dir, report_dir, tmp_path / "row", {"slicers": "row", "band_padding": 12})
    page = _visuals(row, "p01_overview")
    band = next(v for v in page if v["type"] == "shape")
    slicers = [v for v in page if v["type"] == "slicer"]
    assert band["x"] == 24 and band["width"] == 1280 - 2 * 24 and band["y"] == slicers[0]["y"] - 12
    assert page.index(band) < page.index(slicers[0])
    visual = json.loads((Path(row["folder"]) / "definition" / "pages" / "p01_overview" / "visuals" / band["name"] / "visual.json").read_text())
    assert (
        visual["position"]["z"]
        < json.loads((Path(row["folder"]) / "definition" / "pages" / "p01_overview" / "visuals" / slicers[0]["name"] / "visual.json").read_text())["position"][
            "z"
        ]
    )
    assert visual["position"]["height"] == 64 + 2 * 12
    fill = visual["visual"]["objects"]["fill"][1]["properties"]["fillColor"]
    assert "#E9EDF3" in json.dumps(fill) and visual["visual"]["objects"]["fill"][1]["selector"] == {"id": "default"}
    assert (
        not [v for v in _visuals(row, "p01_overview_tip") if v["type"] == "shape"]
        if (Path(row["folder"]) / "definition" / "pages" / "p01_overview_tip").exists()
        else True
    )
