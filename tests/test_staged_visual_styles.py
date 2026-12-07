import json
from copy import deepcopy

import pytest
from pbip_test_support import published_tree
from PIL import Image, ImageDraw
from visual_test_support import prebound_catalog, staged_slicer, staged_text, staged_visual, template_rules

from spotultra.cli import app
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.example.slicers import styles as slicer_styles
from spotultra.commands.design.example.visuals import styles as visual_styles
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core import settings
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import templates as catalog_templates
from spotultra.core.model import spec as model_spec
from spotultra.core.report import slots, writer

SLICERS = [[20, 20, 300, 110], [360, 20, 740, 110]]
PANELS = [[20, 140, 350, 450], [380, 140, 740, 450]]


def _cli(capsys, *args):
    app.main([*args, "--json"])
    output = capsys.readouterr()
    assert not output.err
    return json.loads(output.out)


def _slicers():
    choices = []
    for box, mode, field_type in zip(SLICERS, ("dropdown", "between"), ("text", "date"), strict=True):
        left, top, right, _ = box
        item = staged_slicer(box, mode, field_type=field_type)
        item["surface"].update(background=None, padding=0)
        item["header"] = staged_text([left + 10, top + 8, left + 90, top + 25], bold=True)
        item["items"] = {"box": [left + 10, top + 40, right - 10, top + 75], "text": staged_text([left + 15, top + 48, left + 65, top + 65]), "radius": 0}
        if mode == "between":
            item["slider"] = {"box": [left + 10, top + 80, right - 10, top + 82]}
        choices.append(item)
    return choices


def _visuals():
    chart, grid = staged_visual(PANELS[0]), staged_visual(PANELS[1], "grid")
    chart["chart"]["labels"] = {**staged_text([80, 240, 110, 260]), "position": "InsideCenter"}
    chart["chart"]["legend"] = {**staged_text([260, 185, 330, 205]), "position": "Right"}
    for item in (chart, grid):
        left, top, right, bottom = item["box"]
        item["surface"].update(background=[left + 1, bottom - 10, right - 1, bottom - 1], radius=3, padding=8)
        item["title"] = staged_text([left + 10, top + 10, right - 10, top + 30], bold=True)
    grid["grid"]["header"] = {**staged_text([400, 185, 470, 205], bold=True), "background": [390, 180, 395, 210], "outline": None}
    grid["grid"]["values"] = {**staged_text([400, 230, 460, 250]), "background": [390, 225, 395, 255], "outline": None}
    grid["grid"]["lines"] = {"horizontal": [390, 215, 730, 216], "vertical": None, "width": 1}
    grid["grid"]["columns"] = [
        {"index": 2, "type": "number", "databars": {"positive": [500, 280, 520, 290], "negative": None, "axis": None, "hide_text": False, "reverse": False}}
    ]
    return [chart, grid]


def _stage(catalog_root, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    image = Image.new("RGB", (760, 480), "#EDF0FA")
    draw = ImageDraw.Draw(image)
    for item in _slicers():
        box = item["items"]["box"]
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="#FFFFFF")
        for role, color in ((item["header"], "#182430"), (item["items"]["text"], "#243344")):
            box = role["box"]
            draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=color)
        if item["slider"]:
            box = item["slider"]["box"]
            draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="#4C5262")
    for item in _visuals():
        box = item["box"]
        draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="#FFFFFF")
        roles = [item["title"]] + ([item["grid"][key] for key in ("header", "values")] if item["grid"] else [])
        for role in roles:
            box = role["box"]
            draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill="#182430")
    draw.rectangle((70, 220, 120, 400), fill="#1144CC")
    draw.rectangle((80, 240, 109, 259), fill="#FFFFFF")
    draw.rectangle((260, 185, 329, 204), fill="#182430")
    draw.rectangle((390, 215, 729, 215), fill="#DDE2EB")
    draw.rectangle((500, 280, 519, 289), fill="#2277AA")
    image_path = tmp_path / "report-style.png"
    image.save(image_path)
    identity = _cli(capsys, "example", "--file", str(image_path))["example"]
    _cli(capsys, "example", identity, "canvas", "--box", "0,0,760,480")
    _cli(capsys, "example", identity, "background", "--colour", "#EDF0FA")
    for layer in ("header", "navigation", "figures", "controls"):
        _cli(capsys, "example", identity, "layers", "--layer", layer, "--box", "none")
    for layer, boxes in (("slicers", SLICERS), ("chart-area", PANELS)):
        _cli(capsys, "example", identity, "layers", "--layer", layer, "--regions", json.dumps(boxes))
        _cli(capsys, "example", identity, "layers", "--layer", layer, "--elements", json.dumps(boxes))
    return identity, catalog_examples.example_stage(catalog_root, identity)


def _record(capsys, identity):
    _cli(capsys, "example", identity, "layers", "--layer", "slicers", "--design", json.dumps(_slicers()))
    return _cli(capsys, "example", identity, "layers", "--layer", "chart-area", "--design", json.dumps(_visuals()))


def _property(visual, group, key, container=False):
    entries = visual["visualContainerObjects" if container else "objects"][group]
    entry = next((item for item in entries if not item.get("selector")), entries[0])
    return entry["properties"][key]["expr"]["Literal"]["Value"]


def _colour(visual, group, key, container=False):
    entries = visual["visualContainerObjects" if container else "objects"][group]
    entry = next((item for item in entries if not item.get("selector")), entries[0])
    return entry["properties"][key]["solid"]["color"]["expr"]["Literal"]["Value"]


def test_cli_requires_complete_designs_and_exposes_compiled_styles_for_review(catalog_root, tmp_path, monkeypatch, capsys):
    identity, stage = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    state = _cli(capsys, "example", identity)
    assert set(state["undecided"]) == {"slicers", "chart-area"}
    with pytest.raises(SystemExit) as failed:
        app.main(["example", identity, "review", "--json"])
    assert failed.value.code == 2 and "design choices" in capsys.readouterr().err
    before = (stage / example_staging.STAGE_FILE).read_bytes()
    with pytest.raises(SystemExit) as failed:
        app.main(["example", identity, "layers", "--layer", "slicers", "--design", json.dumps([{"box": box, "mode": "dropdown"} for box in SLICERS]), "--json"])
    assert failed.value.code == 2 and "every slicer states" in capsys.readouterr().err
    assert (stage / example_staging.STAGE_FILE).read_bytes() == before
    assert _record(capsys, identity)["undecided"] == []
    slicers = _cli(capsys, "example", identity, "measure", "--layer", "slicers")
    visuals = _cli(capsys, "example", identity, "measure", "--layer", "chart-area")
    assert len(slicers["slicer_styles"]) == 2 and len(visuals["visual_styles"]) == 2
    assert slicers["slicer_styles"][0]["style"]["objects"]["header"][0]["properties"]["fontColor"] == {"solid": "#182430"}
    assert visuals["visual_styles"][1]["style"]["objects"]["columnHeaders"][0]["properties"]["backColor"] == {"solid": "#FFFFFF"}


def test_cli_saved_styles_define_native_slicers_charts_and_grids_without_promotion_reinterpretation(catalog_root, project_dir, tmp_path, monkeypatch, capsys):
    identity, stage = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    _record(capsys, identity)
    _cli(capsys, "example", identity, "review")
    saved = example_staging.manifest(stage)

    def no_interpretation(*args, **kwargs):
        pytest.fail("template promotion consumes styles already compiled and reviewed during staging")

    monkeypatch.setattr(slicer_styles, "materialize", no_interpretation)
    monkeypatch.setattr(visual_styles, "materialize", no_interpretation)
    made = _cli(capsys, "report-template", "new", "--name", "Reviewed report styles", "--example", identity)
    template = settings.report_template_in(catalog_templates.locate_report_template(catalog_root, made["report_template"]))
    assert [item["slicer"] for item in template["layout"]["slots"] if item["role"] == "slicer"] == [
        item["style"] for item in saved["targets"]["canvas-slicers"]["slicer_styles"]
    ]
    assert [item["visual"] for item in template["layout"]["slots"] if item["role"] == "visual"] == [
        item["style"] for item in saved["targets"]["canvas-chart-area"]["visual_styles"]
    ]
    before = deepcopy(template)
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template_rules())
    spec = {
        "name": "Reviewed report",
        "pages": [
            {
                "name": "Overview",
                "slicers": ["Customer[Segment]", "Order[Shipped]"],
                "visuals": [
                    {
                        "bar": "Current report title",
                        "subtitle": "This subtitle is absent from the source design",
                        "category": "Customer[Segment]",
                        "values": "Revenue",
                    },
                    {"table": "Current grid title", "values": "Customer[Segment], Order[Id], Revenue, Orders", "databars": True},
                ],
            }
        ],
    }
    built = writer.write(spec, model, tmp_path / "native", template, "powerbi://example/Test", "11111111-1111-1111-1111-111111111111")
    items = [json.loads(path.read_text()) for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]
    slicers = sorted((item for item in items if item["visual"]["visualType"] == "slicer"), key=lambda item: item["position"]["x"])
    dropdown, between = (item["visual"] for item in slicers)
    assert _colour(dropdown, "header", "fontColor") == "'#182430'"
    assert _colour(dropdown, "items", "fontColor") == "'#243344'"
    assert _colour(dropdown, "items", "background") == "'#FFFFFF'"
    assert _property(dropdown, "background", "show", True) == "false"
    assert _property(dropdown, "border", "radius", True) == "0D"
    assert _property(between, "data", "mode") == "'Between'" and _property(between, "slider", "show") == "true"
    assert between["query"]["queryState"]["Values"]["projections"][0]["field"]["Column"]["Property"] == "Shipped"
    chart = next(item["visual"] for item in items if item["visual"]["visualType"] == template["visuals"]["bar"]["visual"])
    assert _property(chart, "dataPoint", "fillTransparency") == "0D" and _property(chart, "dataPoint", "borderShow") == "false"
    assert _property(chart, "legend", "position") == "'Right'" and _property(chart, "labels", "labelPosition") == "'InsideCenter'"
    assert _colour(chart, "labels", "color") == "'#FFFFFF'"
    assert not any("fill" in item["properties"] for item in chart["objects"]["dataPoint"])
    assert _property(chart, "subTitle", "show", True) == "false"
    assert _property(chart, "title", "text", True) == "'Current report title'"
    assert _colour(chart, "title", "fontColor", True) == "'#182430'"
    grid = next(item["visual"] for item in items if item["visual"]["visualType"] == "tableEx")
    assert _colour(grid, "columnHeaders", "backColor") == "'#FFFFFF'" and _colour(grid, "columnHeaders", "fontColor") == "'#182430'"
    bars = [item for item in grid["objects"].get("columnFormatting", []) if "dataBars" in item["properties"]]
    assert len(bars) == 1 and bars[0]["selector"]["metadata"].endswith(".Revenue")
    assert bars[0]["properties"]["dataBars"]["positiveColor"]["solid"]["color"]["expr"]["Literal"]["Value"] == "'#2277AA'"
    assert _property(grid, "columnHeaders", "outlineStyle") == "0D"
    assert _property(grid, "values", "outlineStyle") == "0D"
    assert template == before
    pool = {
        "name": "Preview",
        "pages": [{"name": "Overview"}],
        "figures": ["Revenue"],
        "slicers": ['Customer[Segment] dropdown "Segment"'],
        "visuals": spec["pages"][0]["visuals"],
    }
    _, bound = prebound_catalog(catalog_root, template["visuals"], template["rules"]["slicers"]["modes"])
    preview = preview_assembly.composed(pool, slots.read(template["layout"]["slots"]), bound, template["rules"], bound.registry)
    expected = bound.describe("slicer_between_date")["definition"].replace(" between", "", 1)
    assert preview["pages"][0]["slicers"][-1] == expected
    literal = [bound.describe(identity)["definition"] for identity in bound.summary()["visual_ids"]]
    assert all(definition in literal for definition in preview["pages"][0]["visuals"])


def test_changed_geometry_and_stale_styles_invalidate_review_and_block_promotion(catalog_root, tmp_path, monkeypatch, capsys):
    identity, stage = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    _record(capsys, identity)
    original = example_staging.manifest(stage)["targets"]["canvas-chart-area"]["visual_styles"]
    _cli(capsys, "example", identity, "render")
    assert example_staging.manifest(stage)["targets"]["canvas-chart-area"]["visual_styles"] == original
    _cli(capsys, "example", identity, "review")
    record = example_staging.manifest(stage)
    record["targets"]["canvas-chart-area"]["visual_styles_source"] = "stale"
    example_staging.write(stage, record)
    assert _cli(capsys, "example", identity)["reviewed"] is None
    with pytest.raises(SystemExit) as failed:
        app.main(["report-template", "new", "--name", "Stale visuals", "--example", identity, "--json"])
    assert failed.value.code == 2 and "design choices" in capsys.readouterr().err
    _cli(capsys, "example", identity, "render")
    _cli(capsys, "example", identity, "layers", "--layer", "chart-area", "--elements", json.dumps([PANELS[0]]))
    assert "chart-area" in _cli(capsys, "example", identity)["undecided"]
    assert "visual_styles" not in example_staging.manifest(stage)["targets"]["canvas-chart-area"]
