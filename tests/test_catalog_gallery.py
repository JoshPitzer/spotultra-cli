import json
from copy import deepcopy

import pytest
from pbip_test_support import published_tree

from spotultra.commands.design.templates.library import loading as library_loading
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import records as catalog_records
from spotultra.core.report import writer


def _setup(root):
    template = settings.report_template_in(catalog_records.report_template_dir(root))
    model, bound = library_loading.load(root, template["visuals"], template["rules"]["slicers"]["modes"])
    return model, bound, preview_assembly.template_library(template, bound)


def test_ready_catalog_gallery_emits_every_advertised_native_type_with_one_model(catalog_root, tmp_path):
    model, bound, library = _setup(catalog_root)
    before = deepcopy((model, bound.summary(), bound.components))
    report = preview_assembly.gallery(model, bound, library)
    built = writer.write(report, model, tmp_path, library, "powerbi://example/Test", outline=True)
    folder = published_tree(built["folder"], tmp_path / "tree")
    visuals = [json.loads(path.read_text())["visual"] for path in folder.glob("definition/pages/*/visuals/*/visual.json")]
    inventory = library_loading.mapping(catalog_content.preview_dir(catalog_root) / "native-inventory.yaml")
    expected = {entry["native"] for entry in inventory["visuals"] if entry["status"] == "ready"}
    assert expected <= {visual["visualType"] for visual in visuals}
    assert built["pages"] == len(expected)
    assert built["bookmarks"] == 3
    assert (model, bound.summary(), bound.components) == before
    data = json.loads((folder / "definition/report.json").read_text())
    resources = data["resourcePackages"][0]["items"]
    assert any(item["name"] == "catalog-regions.topojson" and item["type"] == "ShapeMap" for item in resources)
    connection = json.loads((folder / "definition.pbir").read_text())["datasetReference"]["byConnection"]["connectionString"]
    assert model.name in connection
    assert built["warnings"] == []


@pytest.mark.parametrize("section", ["figures", "slicers"])
def test_one_prebound_component_can_be_previewed_without_any_image(catalog_root, tmp_path, section):
    model, bound, library = _setup(catalog_root)
    ids = bound.summary()["figure_ids" if section == "figures" else "slicer_ids"]
    identity = f"{section}:{ids[0]}"
    entry = bound.describe(identity)
    before = deepcopy(entry)
    report = preview_assembly.gallery(model, bound, library, identity)
    built = writer.write(report, model, tmp_path, library, "powerbi://example/Test", outline=True)
    assert built["pages"] == 1
    assert entry == before
    assert bound.describe(identity) == before
