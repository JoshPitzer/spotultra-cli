from copy import deepcopy

import pytest
import yaml
from PIL import Image
from visual_test_support import staged_text, staged_visual

from spotultra import config, datafiles
from spotultra.commands.design.example.visuals import styles as visual_styles
from spotultra.commands.design.templates.library import loading as library_loading
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core import settings
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.report import authoring, palette, pbir
from spotultra.core.report.fields import Fields, field_list
from spotultra.core.report.theme import Theme
from spotultra.core.report.visuals.factory import VisualFactory
from spotultra.errors import SpecError

HOME = catalog_packaged.settings_source() / "preview"
RECORDS = [entry for name in ("visual-catalog.yaml", "native-extensions.yaml") for entry in yaml.safe_load((HOME / name).read_text()).get("visuals", [])]
PANEL = [20, 40, 380, 240]


def _targets(definition, scope):
    return {
        slot["target"].split(".", 1)[1]: set(slot.get("native_properties", slot["properties"]))
        for slot in definition["slots"].values()
        if slot["target"].startswith(scope + ".")
    }


def _assert_supported(objects, definition, scope="objects"):
    supported = _targets(definition, scope)
    assert set(objects) <= set(supported)
    for group, entries in objects.items():
        for entry in entries:
            assert set(entry["properties"]) <= supported[group], (group, set(entry["properties"]) - supported[group])


def _setup(root, identity):
    template = settings.report_template_in(catalog_records.report_template_dir(root))
    model, bound = library_loading.load(root)
    library = preview_assembly.template_library(template, bound)
    entry = bound.describe(f"visuals:{identity}")
    report = preview_assembly.gallery(model, bound, library, f"visuals:{identity}")
    definition = report["pages"][0]["visuals"][0]
    kind = next(name for name in definition if name in library["visuals"])
    fields = Fields(model)
    refs = {
        role: [fields.labelled(value)[0] for value in field_list(definition[name])]
        for name, role in library["visuals"][kind]["roles"].items()
        if name in definition
    }
    capability = library["visual_authoring"][entry["native"]]
    members = {palette.key(ref): _members(ref.type) for ref in palette.requirements(refs, capability["palette"])}
    factory = VisualFactory(
        Theme.from_data(library["theme"], library["layout"], None, library["power-bi-theme"], library["styles"]),
        fields,
        library["visuals"],
        library["rules"],
        palette_members=members,
        catalog_defaults=library["catalog_defaults"],
        catalog_components=library["catalog_components"],
        visual_authoring=library["visual_authoring"],
    )
    return definition, kind, library, capability, factory


def _members(data_type):
    return {
        "string": ["One", "Two"],
        "boolean": [False, True],
        "int64": [1, 2],
        "double": [1.25, 2.5],
        "decimal": [1.25, 2.5],
        "dateTime": ["2025-01-01T00:00:00", "2025-02-01T00:00:00"],
    }[data_type]


def test_native_projection_uses_arbitrary_yaml_targets_and_preserves_values_selectors_and_inputs():
    definition = {
        "slots": {
            "custom_ink": {"target": "objects.ink", "properties": {"tint": {"type": {"text": True}}}},
            "custom_surface": {"target": "visualContainerObjects.surface", "properties": {"enabled": {"type": {"bool": True}}}},
        }
    }
    selector = {"metadata": "Fixed.Existing"}
    typed = {"expr": {"Literal": {"Value": "'chosen'"}}}
    objects = {
        "ink": [{"properties": {"tint": typed, "foreign": True}, "selector": selector}],
        "foreign": [{"properties": {"tint": "ignored"}}],
        "surface": [{"properties": {"enabled": True}}],
    }
    before = deepcopy((definition, objects))
    result = authoring.native_objects(definition, objects)
    assert result == {"ink": [{"properties": {"tint": typed}, "selector": selector}]}
    assert authoring.native_objects(definition, objects, scope="visualContainerObjects") == {"surface": [{"properties": {"enabled": True}}]}
    result["ink"][0]["properties"]["tint"]["expr"]["Literal"]["Value"] = "'changed'"
    assert (definition, objects) == before


def test_multiple_yaml_slots_union_properties_sources_and_aliases_with_native_values_last():
    definition = {
        "slots": {
            "ink_text": {
                "target": "objects.ink",
                "properties": {"hue": {"type": {"text": True}}},
                "native_sources": ["base_style"],
                "aliases": {"legacy_tint": {"property": "hue"}},
            },
            "ink_weight": {
                "target": "objects.ink",
                "properties": {"weight": {"type": {"numeric": True}}},
                "native_sources": ["detail_style"],
                "aliases": {"legacy_weight": {"property": "weight"}},
            },
        }
    }
    objects = {
        "base_style": [{"properties": {"legacy_tint": "base"}}],
        "detail_style": [{"properties": {"legacy_tint": "detail", "legacy_weight": 2}}],
        "ink": [{"properties": {"hue": "chosen"}}],
    }
    before = deepcopy((definition, objects))
    capability = authoring.native_capabilities(definition)["ink"]
    assert capability["properties"] == ["hue", "weight"]
    assert capability["sources"] == ["base_style", "detail_style", "ink"]
    assert authoring.native_objects(definition, objects) == {"ink": [{"properties": {"hue": "chosen", "weight": 2}}]}
    assert (definition, objects) == before


def test_conflicting_yaml_aliases_for_the_same_native_target_are_refused():
    definition = {
        "slots": {
            "one": {"target": "objects.ink", "properties": {"hue": {}}, "aliases": {"legacy": {"property": "hue"}}},
            "two": {"target": "objects.ink", "properties": {"weight": {}}, "aliases": {"legacy": {"property": "weight"}}},
        }
    }
    before = deepcopy(definition)
    with pytest.raises(SpecError, match="conflicting aliases"):
        authoring.native_objects(definition, {"ink": [{"properties": {"legacy": "value"}}]})
    assert definition == before


@pytest.mark.parametrize("identity", [entry["id"] for entry in RECORDS])
def test_every_prebound_native_emits_only_declared_formatting_and_keeps_its_query(catalog_root, identity):
    definition, kind, library, capability, factory = _setup(catalog_root, identity)
    before = deepcopy((definition, capability))
    baseline = factory.data_visual(definition, "fixed")[0]
    appearance = {
        "kind": library["visuals"][kind]["style"],
        "visual": kind,
        "palette": ["#123456", "#ABCDEF"],
        "gradient": False,
        "objects": {},
        "container": {"title": [{"properties": {"fontFamily": "Consolas", "fontSize": 19, "fontColor": {"solid": "#102030"}}}]},
    }
    font = next(
        (
            (slot["target"].split(".", 1)[1], name)
            for slot in capability["slots"].values()
            if slot["target"].startswith("objects.")
            for name, control in slot["properties"].items()
            if control.get("type", {}).get("formatting", {}).get("fontFamily")
        ),
        None,
    )
    if font:
        group, prop = font
        appearance["objects"][group] = [{"properties": {prop: "Consolas"}}]
    rendered = factory.data_visual(definition, "fixed", override=appearance)[0]
    assert rendered["query"] == baseline["query"]
    assert rendered["visualType"] == baseline["visualType"]
    for native in (baseline, rendered):
        _assert_supported(native.get("objects", {}), capability)
        _assert_supported(native.get("visualContainerObjects", {}), capability, "visualContainerObjects")
    if font:
        assert any(item["properties"].get(prop) == pbir.literal("Consolas") for item in rendered["objects"][group])
    title = next(item["properties"] for item in rendered["visualContainerObjects"]["title"] if not item.get("selector"))
    assert title["fontSize"] == pbir.literal(19)
    assert title["fontColor"] == pbir.solid("#102030")
    assert (definition, capability) == before


@pytest.mark.parametrize("kind,family,native", [("table", "grid", "tableEx"), ("matrix", "grid", "pivotTable"), ("donut", "chart", "donutChart")])
def test_staged_family_formatting_is_projected_to_the_selected_visual_before_promotion(catalog_root, kind, family, native):
    _, bound = library_loading.load(catalog_root)
    definitions = bound.visual_authoring
    choice = staged_visual(PANEL, family)
    choice["visual"] = kind
    if family == "chart":
        choice["chart"]["labels"] = {**staged_text([50, 100, 130, 130]), "position": "OutsideEnd"}
        choice["appearance"] = {"labels": {"fontFamily": "Consolas", "fontSize": 17, "color": "#5A1030"}}
    if kind == "matrix":
        choice["grid"]["total"] = staged_text([40, 180, 300, 210], bold=True, background=True)
    entry = {"status": "captured", "elements": [{"region": [0, 0, 400, 260], "items": [{"box": PANEL}]}], "design": [choice]}
    before = deepcopy(entry)
    result = visual_styles.materialize(entry, Image.new("RGBA", (400, 260), "#FDFCFB"), bound.registry, definitions)[0]["style"]
    _assert_supported(result["objects"], definitions[native])
    _assert_supported(result["container"], definitions[native], "visualContainerObjects")
    if kind == "table":
        assert "rowHeaders" not in result["objects"]
        assert result["objects"]["values"][0]["properties"]["fontFamily"]
    elif kind == "matrix":
        assert result["objects"]["rowHeaders"][0]["properties"]["fontFamily"]
        assert result["objects"]["rowTotal"][0]["properties"]["fontFamily"]
        assert result["objects"]["columnTotal"][0]["properties"]["fontFamily"]
        subtotals = result["objects"]["subTotals"][0]["properties"]
        assert subtotals["rowSubtotals"] is True and subtotals["columnSubtotals"] is True
    else:
        assert not {"categoryAxis", "valueAxis"} & set(result["objects"])
        labels = result["objects"]["labels"][0]["properties"]
        assert "horizontalAlignment" not in labels
        assert labels["fontFamily"] == "Consolas" and labels["fontSize"] == 17 and labels["color"] == {"solid": "#5A1030"}
        assert labels["position"] == "outside"
    assert entry == before


def test_native_enumerations_use_the_configured_member_fields(monkeypatch):
    keys = config.data(*datafiles.REPORT_AUTHORING)["descriptor_keys"]
    monkeypatch.setitem(keys, "all_members", "choices")
    monkeypatch.setitem(keys, "value", "id")
    members = {"choices": [{"id": 1}, {"id": 2}]}
    for descriptor, value in (({"enumeration": members}, 1), ({"flagsEnumeration": members}, 3), ({"enumerationList": {"members": members}}, [2, 1])):
        assert authoring._typed(value, descriptor, "property") == value
        with pytest.raises(SpecError):
            authoring._typed([4] if isinstance(value, list) else 4, descriptor, "property")
