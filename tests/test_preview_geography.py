import json

import pytest
import yaml
from pbip_test_support import published_tree

from spotultra.commands.design.templates.library import loading as library_loading
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core import pbip
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.model import spec as model_spec
from spotultra.core.model import tmdl
from spotultra.core.report import writer
from spotultra.core.report.fields import Fields


def _preview(catalog_root):
    return catalog_content.preview_dir(catalog_root) / "model.yaml"


def test_shared_preview_model_exposes_typed_geography_without_a_second_model(catalog_root):
    path = _preview(catalog_root)
    raw = yaml.safe_load(path.read_text())
    model, warnings = model_spec.load(path, rules=catalog_packaged.shipped_report_template()["rules"])
    assert warnings == []
    assert model.name == "SpotUltra Template Preview Semantic Model"
    assert all("m" in table and "source" not in table for table in raw["tables"].values())
    assert {measure["name"] for measure in raw["measures"]} <= set(model.measures())
    region = model.table("Region")
    assert region is not None
    columns = {column.name: column for column in region.columns}
    assert set(columns) == {"Region", "Country", "Latitude", "Longitude"}
    assert {name: column.category for name, column in columns.items()} == {
        "Region": None,
        "Country": "Country",
        "Latitude": "Latitude",
        "Longitude": "Longitude",
    }
    assert columns["Country"].type == "string"
    for name in ("Latitude", "Longitude"):
        assert columns[name].type == "double"
        assert columns[name].summarize == "none"
        assert columns[name].hidden
    assert '"Canada", 56.1, -106.3' in region.m
    assert '"Mexico", 23.6, -102.5' in region.m
    assert '"United States", 40.7, -74.0' in region.m


@pytest.mark.parametrize("identity,native", [("azure_map", "azureMap"), ("legacy_map_locations", "map")])
def test_catalog_location_maps_emit_average_measures_for_coordinate_roles(catalog_root, tmp_path, identity, native):
    model, bound = library_loading.load(catalog_root)
    library = preview_assembly.template_library(catalog_content.read_report_template(catalog_records.report_template_dir(catalog_root)), bound)
    report = preview_assembly.gallery(model, bound, library, f"visuals:{identity}")
    result = writer.write(report, model, tmp_path, library, "powerbi://example/Test", outline=True)
    visuals = [json.loads(path.read_text())["visual"] for path in published_tree(result["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]
    visual = next(visual for visual in visuals if visual["visualType"] == native)
    state = visual["query"]["queryState"]
    fields = Fields(model)
    assert state["Category"]["projections"][0]["field"] == fields.ref("Region[Country]").field()
    measures = {measure.name: measure for table in model.tables for measure in table.measures}
    for role, coordinate in (("Y", "Latitude"), ("X", "Longitude")):
        name = f"Average {coordinate}"
        projected = state[role]["projections"]
        assert len(projected) == 1
        assert projected[0]["field"] == fields.ref(name).field()
        assert "Measure" in projected[0]["field"]
        assert measures[name].expr == f"AVERAGE('Region'[{coordinate}])"
    assert result["warnings"] == []


def test_geographic_categories_survive_tmdl_emission(catalog_root, tmp_path):
    model, _ = model_spec.load(_preview(catalog_root), rules=catalog_packaged.shipped_report_template()["rules"])
    output = tmdl.write(model, tmp_path / "build")
    tree = published_tree(output, tmp_path)
    region = (tree / "definition" / "tables" / "Region.tmdl").read_text()
    for name, category in (("Country", "Country"), ("Latitude", "Latitude"), ("Longitude", "Longitude")):
        column = region.split(f"\tcolumn {name}\n", 1)[1].split("\n\tcolumn ", 1)[0]
        assert f"dataCategory: {category}" in column
    measures = (tree / "definition" / "tables" / "_Measures.tmdl").read_text()
    for coordinate in ("Latitude", "Longitude"):
        assert f"measure 'Average {coordinate}' = AVERAGE('Region'[{coordinate}])" in measures
    assert list((tmp_path / "build").iterdir()) == [output] and pbip.identify(output) == ("SemanticModel", model.name)
