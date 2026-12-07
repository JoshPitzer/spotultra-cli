import json
from copy import deepcopy

import pytest
from pbip_test_support import published_tree
from PIL import Image, ImageDraw
from visual_test_support import prebound_catalog, staged_text, staged_visual

from spotultra.commands.design.example.visuals import checks as visual_checks
from spotultra.commands.design.example.visuals import design as visual_design
from spotultra.commands.design.example.visuals import styles as visual_styles
from spotultra.commands.design.templates.library import appearance as library_appearance
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core import settings
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.report import slots, writer
from spotultra.core.report.fields import Fields
from spotultra.errors import ProjectError, SpecError

PANEL = [24, 80, 624, 320]
BAR_SAMPLE = [48, 200, 80, 216]


def _cases():
    for name, entry in catalog_packaged.shipped_report_template()["visuals"].items():
        yield pytest.param(name, False, False, False, id=f"{name}-plain")
        if entry.get("axis"):
            yield pytest.param(name, True, False, False, id=f"{name}-gradient")
        if entry["visual"] in ("tableEx", "pivotTable"):
            for heatmap, databars in ((True, False), (False, True), (True, True)):
                yield pytest.param(name, False, heatmap, databars, id=f"{name}-heatmap-{heatmap}-bars-{databars}")


def _choice(registry, name, gradient=False, heatmap=False, databars=False):
    choice = staged_visual(PANEL, registry[name]["style"])
    choice["visual"] = name
    if choice["chart"]:
        choice["chart"]["marks"]["gradient"] = gradient
    if choice["grid"]:
        grid = choice["grid"]
        grid["header"] = staged_text([40, 96, 100, 112], bold=True, background=True)
        grid["values"] = staged_text([40, 144, 100, 160], background=True)
        grid["heatmap"] = heatmap
        if databars:
            grid["columns"] = [
                {
                    "index": 1,
                    "type": "number",
                    "databars": {"positive": BAR_SAMPLE, "negative": None, "axis": None, "hide_text": False, "reverse": False},
                }
            ]
    return choice


def _entry(choice):
    return {
        "status": "captured",
        "size": [1280, 720],
        "elements": [{"region": PANEL, "items": [{"box": PANEL, "fill": "#FFFFFF", "around": "#F0F2F4", "ink": "#18232E"}]}],
        "design": [choice],
    }


def _image():
    image = Image.new("RGBA", (1280, 720), "#FFFFFF")
    draw = ImageDraw.Draw(image)
    for y in (98, 146):
        for x in range(42, 96, 9):
            draw.rectangle((x, y, x + 3, y + 10), fill="#18232E")
    draw.rectangle((BAR_SAMPLE[0], BAR_SAMPLE[1], BAR_SAMPLE[2] - 1, BAR_SAMPLE[3] - 1), fill="#4FADC8")
    return image


def _slot(style):
    return {"role": "visual", "x": PANEL[0], "y": PANEL[1], "width": PANEL[2] - PANEL[0], "height": PANEL[3] - PANEL[1], "visual": style}


def _gradients(native):
    found = []
    for entry in native["objects"].get("values", []):
        for value in entry["properties"].values():
            rule = value.get("solid", {}).get("color", {}).get("expr", {}).get("FillRule") if isinstance(value, dict) else None
            if rule:
                found.append((entry.get("selector", {}).get("metadata"), rule))
    return found


@pytest.mark.parametrize(("name", "gradient", "heatmap", "databars"), list(_cases()))
def test_admitted_visual_design_reaches_native_preview_with_its_effects(catalog_root, tmp_path, name, gradient, heatmap, databars):
    folder = catalog_records.report_template_dir(catalog_root)
    library = settings.report_template_in(folder)
    registry = library["visuals"]
    choice = _choice(registry, name, gradient, heatmap, databars)
    entry = _entry(choice)
    image = _image()
    source = deepcopy((choice, entry))
    pixels = image.tobytes()

    entry["design"] = visual_design.validate(entry, entry["design"], registry)
    entry["visual_styles"] = visual_styles.materialize(entry, image, registry)
    entry["visual_styles_source"] = visual_checks.fingerprint(entry)
    assert visual_checks.problems(entry, registry) == []
    style = entry["visual_styles"][0]["style"]
    assert style["gradient"] is gradient and style["heatmap"] is heatmap
    assert bool(style["databars"]) is databars

    settings.set_values(folder, {"layout": {"slots": [_slot(style)]}})
    template = settings.report_template_in(folder)
    model, bound = prebound_catalog(catalog_root, template["visuals"], template["rules"]["slicers"]["modes"])
    preserved = deepcopy((model, template, entry))
    report = preview_assembly.composed(
        {"name": "Synthetic Preview", "pages": [{"name": "Overview"}]}, slots.read(template["layout"]["slots"]), bound, template["rules"], registry
    )
    generated = report["pages"][0]["visuals"][0]
    assert name in generated
    fixed = [bound.describe(identity)["definition"] for identity in bound.summary()["visual_ids"]]
    assert generated in fixed
    view = preview_assembly.template_library(template, bound)
    view["layout"]["slots"][0]["visual"] = library_appearance.normalized_style(bound, style, generated, view["visuals"])
    built = writer.write(report, model, tmp_path / "native", view, "powerbi://example/Preview", outline=True)
    natives = [json.loads(path.read_text())["visual"] for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]
    assert len(natives) == 1
    native = natives[0]
    assert native["visualType"] == registry[name]["visual"]
    assert native["query"]["queryState"]
    assert bool(_gradients(native)) is heatmap
    if heatmap:
        fields = Fields(model)
        numeric = {f"{ref.entity}.{ref.prop}" for value in generated["values"] if (ref := fields.labelled(value)[0]).type in ("int64", "double", "decimal")}
        assert {metadata for metadata, _ in _gradients(native)} == numeric
        assert all(rule["Input"] for _, rule in _gradients(native))
    bars = [item for item in native["objects"].get("columnFormatting", []) if "dataBars" in item.get("properties", {})]
    assert bool(bars) is databars
    if databars:
        projections = native["query"]["queryState"]["Values"]["projections"]
        normalized = view["layout"]["slots"][0]["visual"]["databars"]
        assert {item["selector"]["metadata"] for item in bars} == {projections[item["index"]]["queryRef"] for item in normalized}
    native_gradients = [
        item["properties"]["fill"]["solid"]["color"]["expr"]["FillRule"]
        for item in native["objects"].get("dataPoint", [])
        if "FillRule" in item.get("properties", {}).get("fill", {}).get("solid", {}).get("color", {}).get("expr", {})
    ]
    assert bool(native_gradients) is gradient
    assert (model, template, entry) == preserved
    assert choice == source[0] and source[1]["elements"] == entry["elements"]
    assert image.tobytes() == pixels


@pytest.mark.parametrize(("name", "effect"), [("area", "gradient"), ("pie", "under"), ("donut", "under")])
def test_staging_and_template_validation_reject_the_same_unsupported_effect(catalog_root, name, effect):
    folder = catalog_records.report_template_dir(catalog_root)
    template = settings.report_template_in(folder)
    registry = template["visuals"]
    valid = _choice(registry, name)
    entry = _entry(valid)
    style = visual_styles.materialize(entry, _image(), registry)[0]["style"]
    invalid = deepcopy(valid)
    if effect == "gradient":
        invalid["chart"]["marks"]["gradient"] = True
        style["gradient"] = True
    else:
        invalid["chart"]["labels"] = {**staged_text([40, 144, 100, 160]), "position": "Under"}
        style["objects"]["labels"] = [{"properties": {"show": True, "labelPosition": "Under"}}]
    original = {path.name: path.read_bytes() for path in folder.glob("*.yaml")}
    with pytest.raises(ProjectError, match=r"gradient|Cartesian"):
        visual_design.validate(entry, [invalid], registry)
    with pytest.raises(SpecError, match=r"gradient|Cartesian"):
        settings.set_values(folder, {"layout": {"slots": [_slot(style)]}})
    assert {path.name: path.read_bytes() for path in folder.glob("*.yaml")} == original
