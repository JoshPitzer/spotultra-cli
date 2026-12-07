import json
from copy import deepcopy

import pytest
import yaml
from pbip_test_support import published_tree

from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.model import spec as model_spec
from spotultra.core.report import writer
from spotultra.core.report.fields import Fields, field_list
from spotultra.core.report.theme import Theme
from spotultra.core.report.visuals.factory import VisualFactory

SOURCE = catalog_packaged.settings_source() / "preview" / "visual-catalog.yaml"
DATA = yaml.safe_load(SOURCE.read_text())


def _load(root):
    home = catalog_content.preview_dir(root)
    library = settings.report_template_in(catalog_records.report_template_dir(root))
    data = yaml.safe_load((home / "visual-catalog.yaml").read_text())
    model, _ = model_spec.load(home / "model.yaml", rules=data["model_rules"])
    return model, library, data


def _factory(model, library, modes=None):
    theme = Theme.from_data(library["theme"], library["layout"], None, library["power-bi-theme"], library["styles"])
    rules = deepcopy(library["rules"])
    if modes is not None:
        rules["slicers"]["modes"] = modes
    return VisualFactory(theme, Fields(model), library["visuals"], rules)


def test_catalog_init_installs_complete_literal_bound_visual_library(catalog_root):
    model, library, data = _load(catalog_root)
    assert data == DATA and data["model"] == "model.yaml"
    assert data["vocabulary"] == library["visuals"]
    assert data["model_rules"] == library["rules"]
    assert library["rules"]["slicers"]["modes"].items() <= data["modes"].items()
    assert model.name == "SpotUltra Template Preview Semantic Model"
    assert {item["native"] for item in data["visuals"]} == {entry["visual"] for entry in library["visuals"].values()}
    defaults = [item["native"] for item in data["visuals"] if item.get("default")]
    assert len(defaults) == len(set(defaults)) == len(library["visuals"])
    for section in ("visuals", "figures", "slicers"):
        ids = [item["id"] for item in data[section]]
        assert ids and len(ids) == len(set(ids))
    fields = Fields(model)
    for item in data["visuals"]:
        kinds = [key for key in item["definition"] if key in library["visuals"]]
        assert len(kinds) == 1
        entry = library["visuals"][kinds[0]]
        assert item["native"] == entry["visual"]
        for role in entry["roles"]:
            if role in item["definition"]:
                for value in field_list(item["definition"][role]):
                    fields.labelled(value)


@pytest.mark.parametrize("identity", [item["id"] for item in DATA["visuals"]])
def test_every_prebound_visual_emits_its_native_type(catalog_root, tmp_path, identity):
    model, library, data = _load(catalog_root)
    item = next(item for item in data["visuals"] if item["id"] == identity)
    before = json.dumps(item, sort_keys=True)
    result = writer.write(
        {"name": "Visual library proof", "pages": [{"name": "Component", "visuals": [item["definition"]]}]},
        model,
        tmp_path / "out",
        library,
        "powerbi://example/Test",
    )
    folder = published_tree(result["folder"], tmp_path / "tree")
    emitted = [json.loads(path.read_text())["visual"] for path in folder.glob("definition/pages/*/visuals/*/visual.json")]
    matched = [visual for visual in emitted if visual["visualType"] == item["native"]]
    assert len(matched) == 1 and matched[0]["query"]["queryState"]
    assert result["warnings"] == []
    assert before == json.dumps(item, sort_keys=True)


@pytest.mark.parametrize("identity", [item["id"] for item in DATA["figures"]])
def test_every_prebound_figure_uses_shared_model_measures(catalog_root, identity):
    model, library, data = _load(catalog_root)
    item = next(item for item in data["figures"] if item["id"] == identity)
    native = _factory(model, library).card(item["definition"], 600)
    assert native["visualType"] == "cardVisual"
    projections = native["query"]["queryState"]["Data"]["projections"]
    assert projections and all("Measure" in item["field"] for item in projections)
    if isinstance(item["definition"], dict):
        if item["definition"].get("trend"):
            assert native["query"]["queryState"]["TrendVisualCategory"]["projections"]
        if item["definition"].get("with"):
            assert native["objects"]["referenceLabel"]


@pytest.mark.parametrize("identity", [item["id"] for item in DATA["slicers"]])
def test_every_prebound_slicer_has_fixed_compatible_field(catalog_root, identity):
    model, library, data = _load(catalog_root)
    item = next(item for item in data["slicers"] if item["id"] == identity)
    native, filters = _factory(model, library, data["modes"]).slicer(item["definition"])
    assert native["visualType"] == item["native"]
    mode = data["modes"][item["mode"]]
    assert item["native_mode"] == (mode.get("mode") if isinstance(mode, dict) else mode)
    if item["mode"] == "single_select":
        assert native["objects"]["selection"][0]["properties"]["strictSingleSelect"]["expr"]["Literal"]["Value"] == "true"
    assert "filter" not in native["objects"].get("general", [{}])[0].get("properties", {})
    field = item["definition"].split("]", 1)[0] + "]"
    assert [{key: card[key] for key in card if key != "name"} for card in filters] == [{"field": Fields(model).ref(field).field(), "type": "Categorical"}]
    data_type = Fields(model).ref(field).type
    assert data_type in {"date": {"dateTime"}, "number": {"int64", "double", "decimal"}, "text": {"string", "boolean"}}[item["field_type"]]


def test_table_presets_cover_numeric_positions_without_runtime_rebinding(catalog_root):
    model, _, data = _load(catalog_root)
    fields = Fields(model)
    measures = [
        "Revenue",
        "Cost",
        "Margin",
        "Margin %",
        "Units",
        "Orders",
        "Average Order Value",
        "Customers",
        "Target",
        "Attainment %",
        "Revenue Gap",
        "Revenue Prior Year",
        "Revenue vs Prior Year",
        "Units Prior Year",
        "Units vs Prior Year",
    ]
    for count in range(1, len(measures) + 1):
        categorical = next(item["definition"] for item in data["visuals"] if item["id"] == f"table_categorical_{count:02d}")
        numeric = next(item["definition"] for item in data["visuals"] if item["id"] == f"table_numeric_{count:02d}")
        matrix = next(item["definition"] for item in data["visuals"] if item["id"] == f"matrix_numeric_{count:02d}")
        assert categorical["values"] == ["Product[Product]", *measures[:count]]
        assert numeric["values"] == matrix["values"] == measures[:count]
        assert fields.ref(categorical["values"][0]).type == "string"
        assert all(fields.ref(value).kind == "Measure" for value in numeric["values"])
    assert {item["mode"] for item in data["slicers"]} == set(data["modes"])


def test_catalog_covers_every_classical_native_slicer_mode_without_changing_bindings(catalog_root):
    _, _, data = _load(catalog_root)
    native = {item["native_mode"] for item in data["slicers"] if item["native"] == "slicer"}
    assert native == {
        "VerticalList",
        "HorizontalList",
        "Between",
        "Before",
        "After",
        "Basic",
        "Dropdown",
        "Relative",
        "Single",
        "RelativeTime",
        "RelativeDatePicker",
    }
    assert {item["native"] for item in data["slicers"]} == {"slicer", "advancedSlicerVisual"}
