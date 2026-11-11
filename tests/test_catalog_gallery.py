import json
from copy import deepcopy
from pathlib import Path

import pytest

from spotultra.commands import report_template, visual_catalog
from spotultra.core import catalog, settings
from spotultra.core.report import writer


def _setup(root):
    template = settings.report_template_in(catalog.report_template_dir(root))
    model, bound = visual_catalog.load(root, template["visuals"], template["rules"]["slicers"]["modes"])
    return model, bound, report_template._preview_library(template, bound)


def test_ready_catalog_gallery_emits_every_advertised_native_type_with_one_model(catalog_root, tmp_path):
    model, bound, library = _setup(catalog_root)
    before = deepcopy((model, bound.summary(), bound.components))
    report = report_template._catalog_report(model, bound, library)
    built = writer.write(report, model, tmp_path, library, "powerbi://example/Test", outline=True)
    visuals = [json.loads(path.read_text())["visual"] for path in Path(built["folder"]).glob("definition/pages/*/visuals/*/visual.json")]
    inventory = visual_catalog._mapping(catalog.preview_dir(catalog_root) / "native-inventory.yaml")
    expected = {entry["native"] for entry in inventory["visuals"] if entry["status"] == "ready"}
    assert expected <= {visual["visualType"] for visual in visuals}
    assert built["pages"] == len(expected)
    assert built["bookmarks"] == 3
    assert (model, bound.summary(), bound.components) == before
    data = json.loads((built["folder"] / "definition/report.json").read_text())
    resources = data["resourcePackages"][0]["items"]
    assert any(item["name"] == "catalog-regions.topojson" and item["type"] == "ShapeMap" for item in resources)
    connection = json.loads((built["folder"] / "definition.pbir").read_text())["datasetReference"]["byConnection"]["connectionString"]
    assert model.name in connection
    assert built["warnings"] == []


@pytest.mark.parametrize("section", ["figures", "slicers"])
def test_one_prebound_component_can_be_previewed_without_any_image(catalog_root, tmp_path, section):
    model, bound, library = _setup(catalog_root)
    ids = bound.summary()["figure_ids" if section == "figures" else "slicer_ids"]
    identity = f"{section}:{ids[0]}"
    entry = bound.describe(identity)
    before = deepcopy(entry)
    report = report_template._catalog_report(model, bound, library, identity)
    built = writer.write(report, model, tmp_path, library, "powerbi://example/Test", outline=True)
    assert built["pages"] == 1
    assert entry == before
    assert bound.describe(identity) == before
