import json
from copy import deepcopy
from pathlib import Path

import pytest
import yaml
from pbip_test_support import published_tree

from spotultra.commands.design.templates.library import loading as library_loading
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core import settings
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.report import palette, pbir, writer
from spotultra.core.report.fields import Fields, field_list
from spotultra.core.report.theme import Theme
from spotultra.core.report.visuals.factory import VisualFactory

HOME = catalog_packaged.settings_source() / "preview"
RECORDS = [entry for name in ("visual-catalog.yaml", "native-extensions.yaml") for entry in yaml.safe_load((HOME / name).read_text()).get("visuals", [])]
CAPABILITIES = json.loads((Path(__file__).parent / "fixtures" / "native_format_capabilities.json").read_text())["visuals"]
COLOURS = ["#173A5E", "#57A68D", "#C97642"]
EXPLICIT_COLOUR = "#C51D6F"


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
    profile = library["visual_authoring"][entry["native"]]["palette"]
    members = {palette.key(ref): _members(ref.type) for ref in palette.requirements(refs, profile)}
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
    return model, bound, library, entry, report, definition, refs, members, factory


def _members(data_type):
    return {
        "string": ["One", "Two"],
        "boolean": [False, True],
        "int64": [1, 2],
        "double": [1.25, 2.5],
        "decimal": [1.25, 2.5],
        "dateTime": ["2025-01-01T00:00:00", "2025-02-01T00:00:00"],
    }[data_type]


def _properties(objects, group):
    return next(entry["properties"] for entry in objects[group] if not entry.get("selector"))


def _appearance(kind, family):
    return {
        "kind": family,
        "visual": kind,
        "palette": COLOURS,
        "objects": {},
        "container": {
            "title": [{"properties": {"fontFamily": "Consolas", "fontSize": 23, "fontColor": {"solid": "#102030"}}}],
            "background": [{"properties": {"show": True, "color": {"solid": "#FAEBD7"}, "transparency": 0}}],
        },
        "gradient": False,
        "heatmap": False,
        "databars": [],
    }


def test_native_capability_fixture_covers_every_prebound_data_visual():
    assert {entry["native"] for entry in RECORDS} == set(CAPABILITIES)
    assert len({entry["id"] for entry in RECORDS}) == len(RECORDS)


@pytest.mark.parametrize("identity", [entry["id"] for entry in RECORDS])
def test_every_catalog_visual_styles_native_properties_without_changing_bindings(catalog_root, identity):
    model, bound, library, entry, _, definition, refs, members, factory = _setup(catalog_root, identity)
    before = deepcopy((model, library, entry, definition, bound.summary()))
    native = entry["native"]
    colours = palette.objects(COLOURS, refs, members, library["visual_authoring"][native]["palette"])
    supported = CAPABILITIES[native]
    for group, entries in colours.items():
        assert group in supported["colour_objects"], (native, group)
        for item in entries:
            assert set(item["properties"]) <= set(supported["colour_objects"][group]), (native, group, item)
    kind = next(name for name in definition if name in library["visuals"])
    override = _appearance(kind, library["visuals"][kind]["style"])
    if supported["font"]:
        font = supported["font"]
        override["objects"][font["object"]] = [{"properties": {font["family"]: "Consolas", font["size"]: 19}}]
    explicit = next(
        (
            (group, prop)
            for group, entries in colours.items()
            for item in entries
            if not item.get("selector")
            for prop, value in item["properties"].items()
            if isinstance(value, dict) and "solid" in value
        ),
        None,
    )
    if explicit:
        group, prop = explicit
        if group not in override["objects"]:
            override["objects"][group] = [{"properties": {}}]
        override["objects"][group][0]["properties"][prop] = {"solid": EXPLICIT_COLOUR}
    baseline = factory.data_visual(definition, "presentation")[0]
    changed = factory.data_visual(definition, "presentation", override=override)[0]
    assert changed["visualType"] == baseline["visualType"] == native
    assert changed["query"] == baseline["query"]
    expected = pbir.styled(override)
    for group in override["container"]:
        properties = _properties(changed["visualContainerObjects"], group)
        assert _properties(expected["container"], group).items() <= properties.items()
    if supported["font"]:
        font = supported["font"]
        actual = _properties(changed["objects"], font["object"])
        wanted = _properties(expected["objects"], font["object"])
        assert actual[font["family"]] == wanted[font["family"]]
        assert actual[font["size"]] == wanted[font["size"]]
    if explicit:
        group, prop = explicit
        assert _properties(changed["objects"], group)[prop] == pbir.solid(EXPLICIT_COLOUR)
    assert (model, library, entry, definition, bound.summary()) == before


@pytest.mark.parametrize("identity", list({entry["native"]: entry["id"] for entry in RECORDS}.values()))
def test_every_native_catalog_type_accepts_new_bounds_without_changing_its_query(catalog_root, tmp_path, identity):
    model, _, library, entry, report, definition, _, members, factory = _setup(catalog_root, identity)
    kind = next(name for name in definition if name in library["visuals"])
    appearance = _appearance(kind, library["visuals"][kind]["style"])
    original = deepcopy((report, library))
    expected = factory.data_visual(definition, "presentation")[0]["query"]
    for index, bounds in enumerate(({"x": 43, "y": 71, "width": 1100, "height": 600}, {"x": 133, "y": 163, "width": 800, "height": 430})):
        selected = deepcopy(library)
        selected["layout"]["slots"] = [{"role": "visual", **bounds, "visual": appearance}]
        built = writer.write(report, model, tmp_path / str(index), selected, "powerbi://example/Test", palette_members=members)
        visuals = [json.loads(path.read_text()) for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]
        container = next(item for item in visuals if item["visual"]["visualType"] == entry["native"])
        assert {key: container["position"][key] for key in bounds} == bounds
        assert container["visual"]["query"] == expected
        assert built["warnings"] == []
    assert (report, library) == original
