import json
from copy import deepcopy

import pytest
import yaml
from pbip_test_support import published_tree

from spotultra.commands.design.templates.library import appearance as library_appearance
from spotultra.commands.design.templates.library import catalog as library_catalog
from spotultra.commands.design.templates.library import selection as library_selection
from spotultra.commands.design.templates.library import terms as library_terms
from spotultra.core import settings
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.model import spec as model_spec
from spotultra.core.report import slots, writer
from spotultra.core.report.fields import Fields
from spotultra.core.report.layout import Box
from spotultra.errors import ProjectError


def _loaded(catalog_root, registry=None, modes=None):
    library = settings.report_template_in(catalog_records.report_template_dir(catalog_root))
    model, _ = model_spec.load(catalog_content.preview_dir(catalog_root) / "model.yaml", rules=library["rules"])
    source = catalog_content.preview_dir(catalog_root) / library_terms.CATALOG_FILE
    data = yaml.safe_load(source.read_text())
    extension_path = source.with_name("native-extensions.yaml")
    if extension_path.is_file():
        extension = yaml.safe_load(extension_path.read_text())
        for key in ("vocabulary", "modes", "assets", "report_defaults"):
            data[key] = {**data.get(key, {}), **extension.get(key, {})}
        for key in ("visuals", "figures", "slicers", "components"):
            data[key] = [*data.get(key, []), *extension.get(key, [])]
    selected = library_catalog.Catalog.read(source, model, registry or library["visuals"], modes or library["rules"]["slicers"]["modes"])
    return selected, data, model, library


def _slot(library, kind, indexes=(), **changes):
    style = {
        "kind": library["visuals"][kind]["style"],
        "visual": kind,
        "palette": [],
        "objects": {},
        "container": {},
        "gradient": False,
        "heatmap": False,
        "databars": [
            {"index": index, "type": "number", "positive": "#78AADD", "negative": None, "axis": None, "hide_text": False, "reverse": False} for index in indexes
        ],
        **changes,
    }
    return slots.Slot("visual", Box(24, 80, 600, 240), visual=style)


@pytest.mark.parametrize("kind", list(catalog_packaged.shipped_report_template()["visuals"]))
def test_every_visual_selects_an_already_bound_catalog_definition_and_emits(catalog_root, tmp_path, kind):
    selected, data, model, library = _loaded(catalog_root)
    slot = _slot(library, kind)
    original = deepcopy((model, library, slot, data))
    generated = library_selection.visual(selected, slot)
    native = library["visuals"][kind]["visual"]
    assert generated in [entry["definition"] for entry in data["visuals"] if entry["native"] == native]
    view = deepcopy(library)
    view["layout"]["slots"] = [{"role": "visual", "x": 24, "y": 80, "width": 600, "height": 240, "visual": slot.visual}]
    built = writer.write({"name": "Prebound preview", "pages": [{"name": "Overview", "visuals": [generated]}]}, model, tmp_path, view, "powerbi://example/Test")
    visuals = [json.loads(path.read_text())["visual"] for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]
    assert [visual["visualType"] for visual in visuals] == [native]
    assert (model, library, slot, data) == original


def test_library_is_installed_by_catalog_init_and_resolves_all_bindings_once(catalog_root, monkeypatch):
    selected, data, _, library = _loaded(catalog_root)
    summary = selected.summary()
    assert summary["model"] == "model.yaml"
    assert set(summary["native_data_visuals"]) >= {entry["visual"] for entry in library["visuals"].values()}
    assert summary["visuals"] == len(data["visuals"])
    monkeypatch.setattr(Fields, "labelled", lambda *args: pytest.fail("selection must not discover or validate new model bindings"))
    for index in range(100):
        slot = _slot(library, "table", (1, 2, 3))
        definition = library_selection.visual(selected, slot, index)
        library_appearance.normalized_style(selected, slot.visual, definition)
        library_selection.figure(selected, slots.Slot("figure", Box(0, 0, 200, 100)), index)
        library_selection.slicer(selected, slots.Slot("slicer", Box(0, 0, 200, 100)), library["rules"]["slicers"]["modes"], index)


@pytest.mark.parametrize("indexes", [(1, 2, 3), (0, 1, 2), (1, 4, 8), (2,), ()])
def test_scoped_formatting_selects_a_prebuilt_preset_without_reordering_fields(catalog_root, indexes):
    selected, data, model, library = _loaded(catalog_root)
    slot = _slot(library, "table", indexes)
    generated = library_selection.visual(selected, slot, 70)
    assert generated in [entry["definition"] for entry in data["visuals"] if entry["native"] == "tableEx"]
    fields = Fields(model)
    assert all(fields.ref(generated["values"][index]).type in library_terms.NUMERIC for index in indexes)
    assert len(set(generated["values"])) == len(generated["values"])
    if indexes and 0 not in indexes:
        assert fields.ref(generated["values"][0]).type in ("string", "boolean")


def test_outlying_source_scope_adapts_only_appearance_on_a_fixed_catalog_visual(catalog_root):
    selected, data, model, library = _loaded(catalog_root)
    slot = _slot(library, "table", (900, 901, 902))
    before = deepcopy(slot)
    generated = library_selection.visual(selected, slot)
    definition_before = deepcopy(generated)
    normalized = library_appearance.normalized_style(selected, slot.visual, generated)
    assert generated in [entry["definition"] for entry in data["visuals"] if entry["native"] == "tableEx"]
    assert len(normalized["databars"]) == 3
    fields = Fields(model)
    assert all(fields.ref(generated["values"][entry["index"]]).type in library_terms.NUMERIC for entry in normalized["databars"])
    assert generated == definition_before and slot == before


def test_alias_changes_role_names_and_keeps_every_fixed_field_binding(catalog_root):
    original = catalog_packaged.shipped_report_template()["visuals"]
    registry = deepcopy(original)
    registry["horizontal"] = {**registry.pop("bar"), "roles": {"grouping": "Category", "metrics": "Y", "hover": "Tooltips"}}
    selected, _, _, library = _loaded(catalog_root, registry)
    slot = _slot(library, "bar")
    slot.visual["visual"] = "horizontal"
    generated = library_selection.visual(selected, slot)
    assert generated == {"horizontal": "Revenue by region", "grouping": "Region[Region]", "metrics": ["Revenue"]}


@pytest.mark.parametrize("mode", ["dropdown", "between", "list", "tiles"])
def test_slicer_binding_is_predefined_and_mode_is_left_to_staged_appearance(catalog_root, mode):
    selected, data, _, library = _loaded(catalog_root)
    slot = slots.Slot("slicer", Box(0, 0, 200, 100), slicer={"mode": mode})
    generated = library_selection.slicer(selected, slot, library["rules"]["slicers"]["modes"])
    assert generated in [entry["definition"].replace(" " + entry["mode"], "", 1) for entry in data["slicers"] if entry["mode"] == mode]


def test_custom_slicer_mode_alias_preserves_fixed_field_and_caption(catalog_root):
    selected, data, _, _ = _loaded(catalog_root, modes={"menu": "Dropdown"})
    slot = slots.Slot("slicer", Box(0, 0, 200, 100), slicer={"mode": "menu", "field_type": "text"})
    generated = library_selection.slicer(selected, slot, {"menu": "Dropdown"})
    assert generated in [
        entry["definition"].replace(" dropdown", "", 1) for entry in data["slicers"] if entry["mode"] == "dropdown" and entry["field_type"] == "text"
    ]


def test_staged_simple_cards_never_receive_unobserved_references_or_trends(catalog_root):
    selected, data, _, _ = _loaded(catalog_root)
    slot = slots.Slot("figure", Box(0, 0, 200, 100), figure={"objects": {}})
    choices = [library_selection.figure(selected, slot, index) for index in range(50)]
    assert all(choice in [entry["definition"] for entry in data["figures"]] for choice in choices)
    assert all(not isinstance(choice, dict) or not {"with", "trend"} & choice.keys() for choice in choices)


def test_selected_definitions_and_summary_are_independent_copies(catalog_root):
    selected, _, _, library = _loaded(catalog_root)
    first = library_selection.visual(selected, _slot(library, "bar"))
    first["values"].append("Invented measure")
    summary = selected.summary()
    summary["visual_ids"].clear()
    assert library_selection.visual(selected, _slot(library, "bar"))["values"] == ["Revenue"]
    assert selected.summary()["visual_ids"]


@pytest.mark.parametrize("defect", ["binding", "coverage", "duplicate", "default", "model", "slicer_type"])
def test_invalid_library_is_refused_at_setup_not_repaired_from_an_example(catalog_root, defect):
    _, data, model, library = _loaded(catalog_root)
    if defect == "binding":
        data["visuals"][0]["definition"]["values"] = ["Missing[Field]"]
    elif defect == "coverage":
        data["visuals"] = [entry for entry in data["visuals"] if entry["native"] != "clusteredBarChart"]
    elif defect == "duplicate":
        data["visuals"].append(deepcopy(data["visuals"][0]))
    elif defect == "default":
        data["visuals"][0]["default"] = False
    elif defect == "model":
        data["model"] = "another-model.yaml"
    else:
        data["slicers"][0]["field_type"] = "text"
    with pytest.raises(ProjectError):
        library_catalog.Catalog(data, model, library["visuals"], library["rules"]["slicers"]["modes"])


def test_missing_catalog_never_falls_back_to_package_data(catalog_root, tmp_path):
    _, _, model, library = _loaded(catalog_root)
    with pytest.raises(ProjectError, match="catalog init"):
        library_catalog.Catalog.read(tmp_path / "missing.yaml", model, library["visuals"], library["rules"]["slicers"]["modes"])


def test_explicit_component_id_selects_its_fixed_recipe_and_exposes_alias_metadata(catalog_root):
    selected, data, _, _ = _loaded(catalog_root)
    entry = next(entry for entry in data["visuals"] if entry["id"] == "bar_comparison")
    alias = selected.registry[entry["id"]]
    slot = slots.Slot("visual", Box(0, 0, 500, 300), visual={"visual": entry["id"], "kind": alias["style"]})
    definition = library_selection.visual(selected, slot)
    assert definition[entry["id"]] == entry["definition"]["bar"]
    assert definition["values"] == entry["definition"]["values"]
    assert selected.describe(entry["id"])["definition"] == entry["definition"]
    assert entry["id"] not in selected.vocabulary and entry["id"] in selected.registry


def test_prebound_defaults_are_applied_before_template_look_even_without_data_bars(catalog_root):
    selected, data, _, library = _loaded(catalog_root)
    slot = _slot({**library, "visuals": selected.registry}, "shape_map")
    definition = library_selection.visual(selected, slot)
    entry = next(entry for entry in data["visuals"] if entry["native"] == "shapeMap")
    defaults = entry["objects"]
    original = deepcopy((slot, definition, defaults))
    look = library_appearance.normalized_style(selected, slot.visual, definition)
    assert all(key in look["objects"] for key in defaults)
    assert look["databars"] == []
    assert (slot, definition, defaults) == original
    assert selected.assets and "ShapeMap" in selected.asset_types.values()


def test_public_catalog_properties_and_description_are_independent_copies(catalog_root):
    selected, _, _, _ = _loaded(catalog_root)
    selected.registry.clear()
    selected.modes.clear()
    selected.model_rules.clear()
    selected.assets.clear()
    selected.components.clear()
    record = selected.describe("bar")
    record["definition"]["values"].clear()
    assert selected.registry and selected.modes and selected.model_rules
    assert selected.describe("bar")["definition"]["values"]
    with pytest.raises(ProjectError, match="does not exist"):
        selected.describe("unknown")


def test_slicer_selection_preserves_native_identity_when_source_field_type_differs(catalog_root):
    selected, data, _, _ = _loaded(catalog_root)
    modes = selected.modes
    slot = slots.Slot("slicer", Box(0, 0, 200, 100), slicer={"mode": "input", "field_type": "number"})
    before = deepcopy(slot)
    definition = library_selection.slicer(selected, slot, modes)
    candidates = [entry for entry in data["slicers"] if entry["native"] == "textSlicer"]
    assert definition in [entry["definition"].replace(" " + entry["mode"], "", 1) for entry in candidates]
    normalized = library_appearance.normalized_slicer(selected, slot.slicer, definition, modes)
    assert normalized["mode"] == "input" and normalized["field_type"] == "text"
    assert slot == before


@pytest.mark.parametrize("defect", ["native", "column", "measure_entity", "undeclared_role", "resource"])
def test_raw_component_bindings_and_resources_are_validated_when_catalog_loads(catalog_root, defect):
    _, data, model, library = _loaded(catalog_root)
    if defect == "resource":
        entry = next(item for item in data["components"] if item["native"] == "image")
        entry["definition"]["objects"]["general"][0]["properties"]["imageUrl"]["expr"]["ResourcePackageItem"]["ItemName"] = "missing-resource.svg"
    elif defect == "column":
        entry = next(item for item in data["components"] if item["native"] == "slicer")
        projection = entry["definition"]["query"]["queryState"]["Values"]["projections"][0]
        projection["field"]["Column"]["Property"] = "Wrong model field"
    else:
        entry = next(item for item in data["components"] if item["native"] == "cardVisual")
        if defect == "native":
            entry["definition"]["visualType"] = "tableEx"
        elif defect == "measure_entity":
            projection = entry["definition"]["query"]["queryState"]["Data"]["projections"][0]
            projection["field"]["Measure"]["Expression"]["SourceRef"]["Entity"] = "Different model table"
        else:
            entry["bindings"] = {}
    with pytest.raises(ProjectError, match="prebound component"):
        library_catalog.Catalog(data, model, library["visuals"], library["rules"]["slicers"]["modes"])


def test_report_and_render_defaults_are_predefined_independent_copies(catalog_root):
    selected, data, _, _ = _loaded(catalog_root)
    assert selected.report_defaults == data["report_defaults"]
    selected.report_defaults["bookmarks"].clear()
    assert selected.report_defaults["bookmarks"]
    defaults = selected.render_defaults
    assert defaults["shape_map"]["objects"] == next(item["objects"] for item in data["visuals"] if item["native"] == "shapeMap" and item.get("default"))
    assert defaults["shape_map"]["visual"] == "shape_map" and defaults["shape_map"]["kind"] == "plain"
    defaults["shape_map"]["objects"].clear()
    assert selected.render_defaults["shape_map"]["objects"]


@pytest.mark.parametrize(
    ("pin", "binding", "expected_id", "unmet"),
    [
        (None, None, "bar_series", False),
        (None, "series", "bar_series", False),
        (None, "measures", "bar_comparison", False),
        ("bar", "series", "bar", True),
        ("bar_comparison", "measures", "bar_comparison", False),
    ],
)
def test_preview_honors_legend_and_reports_any_lost_features(catalog_root, tmp_path, pin, binding, expected_id, unmet):
    selected, _, model, library = _loaded(catalog_root)
    gap = {"feature": "two-tone stripe inside each bar", "box": [32, 95, 70, 111]}
    slot = _slot(library, "bar", objects={"legend": [{"properties": {"show": True}}]}, unrepresented=[gap])
    if pin:
        slot.visual["preview_component"] = pin
    if binding:
        slot.visual["legend_binding"] = binding
    chart = library_selection.visual(selected, slot)
    assert chart == selected.describe(expected_id)["definition"]
    library["layout"]["slots"] = [{"role": "visual", "x": 24, "y": 80, "width": 600, "height": 240, "visual": slot.visual}]
    built = writer.write({"name": "Reviewed", "pages": [{"name": "Overview", "visuals": [chart]}]}, model, tmp_path, library, "powerbi://example/Test")
    path = next(published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json"))
    emitted = json.loads(path.read_text())["visual"]["query"]["queryState"]
    assert ("Series" in emitted) == (expected_id == "bar_series")
    assert len(emitted["Y"]["projections"]) == (2 if expected_id == "bar_comparison" else 1)
    assert any(gap["feature"] in message for message in built["warnings"])
    assert any("cannot show the reviewed" in message for message in built["warnings"]) is unmet
