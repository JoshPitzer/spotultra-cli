from copy import deepcopy

import yaml

from spotultra.commands import report_template, visual_catalog
from spotultra.core import catalog
from spotultra.core.report import palette, pbir
from spotultra.core.report.fields import Fields, field_list
from spotultra.core.report.theme import Theme
from spotultra.core.report.visuals import VisualFactory


def _render(root):
    model, bound = visual_catalog.load(root)
    template = catalog.read_report_template(catalog.report_template_dir(root))
    library = report_template._preview_library(template, bound)
    definition = bound.describe("visuals:treemap")["definition"]
    fields = Fields(model)
    refs = {
        role: [fields.ref(value) for value in field_list(definition[name])]
        for name, role in library["visuals"]["treemap"]["roles"].items()
        if name in definition
    }
    profile = library["visual_authoring"]["treemap"]["palette"]
    members = {palette.key(ref): ["Hardware", "Software"] for ref in palette.requirements(refs, profile)}
    factory = VisualFactory(
        Theme.from_data(library["theme"], library["layout"], None, library["power-bi-theme"], library["styles"]),
        fields,
        library["visuals"],
        library["rules"],
        palette_members=members,
        visual_authoring=library["visual_authoring"],
    )
    return definition, factory.data_visual(
        definition,
        "proof",
        override={"kind": library["visuals"]["treemap"]["style"], "visual": "treemap", "palette": ["#123456", "#ABCDEF"]},
    )[0]


def test_yaml_palette_route_changes_native_formatting_without_changing_model_bindings(catalog_root):
    folder = catalog.report_template_dir(catalog_root)
    before_files = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
    definition, before = _render(catalog_root)
    fixed = deepcopy(definition)
    index = catalog_root / catalog.SETTINGS_DIR / catalog.VISUAL_AUTHORING_FILE
    filename = yaml.safe_load(index.read_text())["visuals"]["treemap"]
    path = index.parent / filename
    data = yaml.safe_load(path.read_text())
    data["palette"] = {"mode": "properties", "targets": [{"object": "labels", "property": "color"}]}
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    after_definition, after = _render(catalog_root)
    assert after_definition == fixed
    assert after["query"] == before["query"]
    assert before["objects"]["dataPoint"]
    assert "dataPoint" not in after["objects"]
    assert after["objects"]["labels"][0]["properties"]["color"] == pbir.solid("#123456")
    assert all(path.read_bytes() == value for path, value in before_files.items())
