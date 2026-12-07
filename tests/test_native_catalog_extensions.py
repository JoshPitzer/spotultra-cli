import json
from copy import deepcopy

import pytest
import yaml
from pbip_test_support import published_tree

from spotultra.core import pbip, settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.model import spec as model_spec
from spotultra.core.model import tmdl
from spotultra.core.report import pbir, writer
from spotultra.core.report.fields import Fields, field_list

HOME = catalog_packaged.settings_source() / "preview"
DATA = yaml.safe_load((HOME / "native-extensions.yaml").read_text())
INVENTORY = yaml.safe_load((HOME / "native-inventory.yaml").read_text())
EXPECTED_NATIVE = {
    "actionButton",
    "advancedSlicerVisual",
    "aiNarratives",
    "areaChart",
    "azureMap",
    "barChart",
    "bookmarkNavigator",
    "card",
    "cardVisual",
    "clusteredBarChart",
    "clusteredColumnChart",
    "columnChart",
    "decompositionTreeVisual",
    "donutChart",
    "filledMap",
    "funnel",
    "ganttChart",
    "gauge",
    "hundredPercentStackedAreaChart",
    "hundredPercentStackedBarChart",
    "hundredPercentStackedColumnChart",
    "image",
    "keyDriversVisual",
    "kpi",
    "lineChart",
    "lineClusteredColumnComboChart",
    "lineStackedColumnComboChart",
    "listSlicer",
    "map",
    "multiRowCard",
    "pageNavigator",
    "pieChart",
    "pivotTable",
    "pythonVisual",
    "qnaVisual",
    "rdlVisual",
    "ribbonChart",
    "scatterChart",
    "scorecard",
    "scriptVisual",
    "shape",
    "shapeMap",
    "slicer",
    "stackedAreaChart",
    "tableEx",
    "textSlicer",
    "textbox",
    "treemap",
    "waterfallChart",
}


def _library(root):
    library = settings.report_template_in(catalog_records.report_template_dir(root))
    library = deepcopy(library)
    library["visuals"].update(DATA["vocabulary"])
    library["rules"]["slicers"]["modes"].update(DATA["modes"])
    library["assets"] = {name: (catalog_content.preview_dir(root) / item["file"]).read_bytes() for name, item in DATA["assets"].items()}
    library["asset_types"] = {name: item["type"] for name, item in DATA["assets"].items()}
    model, warnings = model_spec.load(catalog_content.preview_dir(root) / "model.yaml", rules=library["rules"])
    assert warnings == []
    return model, library


def test_native_inventory_is_complete_and_does_not_advertise_prerequisite_records_as_ready(catalog_root):
    assert {item["native"] for item in INVENTORY["visuals"]} == EXPECTED_NATIVE
    assert len(INVENTORY["visuals"]) == len(EXPECTED_NATIVE)
    assert "AppSource" in INVENTORY["scope"]
    base = yaml.safe_load((catalog_content.preview_dir(catalog_root) / "visual-catalog.yaml").read_text())
    ids = {
        item["id"] for section in (base["visuals"], base["figures"], base["slicers"], DATA["visuals"], DATA["slicers"], DATA["components"]) for item in section
    }
    for item in INVENTORY["visuals"]:
        assert item["status"] in ("ready", "conditional")
        if item["status"] == "ready":
            assert item["catalog_ids"] and set(item["catalog_ids"]) <= ids
        else:
            assert item["prerequisites"] and item["catalog_ids"] == []
    assert next(item for item in INVENTORY["visuals"] if item["native"] == "bookmarkNavigator")["status"] == "ready"


def test_ready_extension_bindings_are_literal_shared_model_fields(catalog_root):
    model, _ = _library(catalog_root)
    fields = Fields(model)
    assert DATA["model"] == INVENTORY["model"] == "model.yaml"
    assert model.name == "SpotUltra Template Preview Semantic Model"
    for item in DATA["visuals"]:
        kind = next(name for name in item["definition"] if name in DATA["vocabulary"])
        entry = DATA["vocabulary"][kind]
        assert item["native"] == entry["visual"]
        for key in entry["roles"]:
            if key in item["definition"]:
                for value in field_list(item["definition"][key]):
                    fields.labelled(value)
    for item in DATA["components"]:
        assert item["definition"]["visualType"] == item["native"]
        for role, values in item["bindings"].items():
            projected = item["definition"]["query"]["queryState"][role]["projections"]
            assert len(projected) == len(field_list(values))
            for field, projection in zip(field_list(values), projected, strict=True):
                assert fields.ref(field).field() == projection["field"]


@pytest.mark.parametrize("identity", [item["id"] for item in DATA["visuals"]])
def test_every_ready_standard_extension_emits_prebound_native_fields(catalog_root, tmp_path, identity):
    model, library = _library(catalog_root)
    item = next(item for item in DATA["visuals"] if item["id"] == identity)
    kind = next(name for name in item["definition"] if name in DATA["vocabulary"])
    before = deepcopy((model, item))
    library["layout"]["slots"] = [
        {
            "role": "visual",
            "x": 24,
            "y": 80,
            "width": 600,
            "height": 300,
            "visual": {
                "kind": "plain",
                "visual": kind,
                "palette": [],
                "objects": item.get("objects", {}),
                "container": {},
                "gradient": False,
                "heatmap": False,
                "databars": [],
            },
        }
    ]
    result = writer.write(
        {"name": "Native catalog proof", "pages": [{"name": "Preview", "visuals": [item["definition"]]}]}, model, tmp_path, library, "powerbi://example/Test"
    )
    folder = published_tree(result["folder"], tmp_path / "tree")
    found = [json.loads(path.read_text())["visual"] for path in folder.glob("definition/pages/*/visuals/*/visual.json")]
    assert len(found) == 1 and found[0]["visualType"] == item["native"]
    state = found[0]["query"]["queryState"]
    assert state
    fields = Fields(model)
    for key, role in DATA["vocabulary"][kind]["roles"].items():
        if key in item["definition"]:
            expected = [fields.labelled(value)[0].field() for value in field_list(item["definition"][key])]
            assert [projection["field"] for projection in state[role]["projections"]] == expected
    if item["native"] == "shapeMap":
        report = json.loads((folder / "definition/report.json").read_text())
        resources = [resource for package in report["resourcePackages"] for resource in package["items"]]
        assert next(resource for resource in resources if resource["name"] == "catalog-regions.topojson")["type"] == "ShapeMap"
        assert (folder / "StaticResources/RegisteredResources/catalog-regions.topojson").read_bytes() == library["assets"]["catalog-regions.topojson"]
    assert (model, item) == before


def test_shape_map_asset_and_binding_keys_are_self_contained(catalog_root):
    topology = json.loads((catalog_content.preview_dir(catalog_root) / DATA["assets"]["catalog-regions.topojson"]["file"]).read_text())
    assert topology["type"] == "Topology"
    keys = {geometry["properties"]["name"] for geometry in topology["objects"]["regions"]["geometries"]}
    assert keys == {"North", "South", "East", "West"}
    definition = next(item for item in DATA["visuals"] if item["native"] == "shapeMap")
    assert definition["definition"]["location"] == "Region[Region]"
    encoded = pbir.styled(definition["objects"])
    content = encoded["shape"][0]["properties"]["map"]["geoJson"]["content"]
    assert content == pbir.resource("catalog-regions.topojson")


def test_gantt_uses_fixed_task_dates_and_one_existing_shared_model(catalog_root, tmp_path):
    model, _ = _library(catalog_root)
    project = model.table("Project")
    assert project and {column.name: column.type for column in project.columns}["Start"] == "dateTime"
    assert {column.name: column.type for column in project.columns}["Finish"] == "dateTime"
    measures = {item.name: item for table in model.tables for item in table.measures}
    assert measures["Task Start"].expr == "MIN('Project'[Start])"
    assert measures["Task Finish"].expr == "MAX('Project'[Finish])"
    assert measures["Task Completion"].expr == "AVERAGE('Project'[Completion])"
    definition = next(item["definition"] for item in DATA["visuals"] if item["native"] == "ganttChart")
    assert definition["task"] == "Project[Task]"
    assert definition["start"] == "Task Start" and definition["finish"] == "Task Finish"
    folder = tmdl.write(model, tmp_path)
    assert pbip.identify(folder) == ("SemanticModel", "SpotUltra Template Preview Semantic Model")
    assert folder == pbip.folder(tmp_path, "semantic_model")


@pytest.mark.parametrize("identity", [item["id"] for item in DATA["slicers"]])
def test_all_extra_slicer_families_and_modes_are_prebound(catalog_root, identity):
    from spotultra.core.report.theme import Theme
    from spotultra.core.report.visuals.factory import VisualFactory

    model, library = _library(catalog_root)
    item = next(item for item in DATA["slicers"] if item["id"] == identity)
    factory = VisualFactory(
        Theme.from_data(library["theme"], library["layout"], None, library["power-bi-theme"], library["styles"]),
        Fields(model),
        library["visuals"],
        library["rules"],
    )
    native, filters = factory.slicer(item["definition"])
    assert native["visualType"] == item["native"]
    assert "filter" not in native["objects"].get("general", [{}])[0].get("properties", {})
    assert [sorted(card) for card in filters] == [["field", "name", "type"]] and filters[0]["type"] == "Categorical"
    field = item["definition"].partition("]")[0] + "]"
    projection = native["query"]["queryState"]["Values"]["projections"][0]
    assert projection["field"] == Fields(model).ref(field).field()
    if item["native_mode"]:
        assert native["objects"]["data"][0]["properties"]["mode"]["expr"]["Literal"]["Value"] == f"'{item['native_mode']}'"


def test_classical_slicer_native_modes_have_complete_prebound_coverage(catalog_root):
    base = yaml.safe_load((catalog_content.preview_dir(catalog_root) / "visual-catalog.yaml").read_text())
    modes = {item["native_mode"] for item in [*base["slicers"], *DATA["slicers"]] if item["native"] == "slicer"}
    assert modes == {
        "Basic",
        "Dropdown",
        "Between",
        "Single",
        "Before",
        "After",
        "Relative",
        "RelativeTime",
        "RelativeDatePicker",
        "VerticalList",
        "HorizontalList",
    }


def test_bookmark_navigator_is_prebuilt_against_explicit_synthetic_report_bookmarks():
    component = next(item for item in DATA["components"] if item["native"] == "bookmarkNavigator")
    assert component["bindings"] == {} and component["definition"]["query"]["queryState"] == {}
    assert "bookmarkGroup" not in json.dumps(component["definition"])
    assert DATA["report_defaults"]["bookmarks"] == [
        {"name": "catalog_overview", "displayName": "Overview", "page": 0},
        {"name": "catalog_mix", "displayName": "Mix", "page": 1},
        {"name": "catalog_detail", "displayName": "Detail", "page": 2},
    ]
