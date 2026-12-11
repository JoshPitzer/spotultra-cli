from dataclasses import dataclass

from spotultra.commands.design.templates.library import loading as library_loading
from spotultra.commands.design.templates.library.catalog import Catalog
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core import settings
from spotultra.core.catalog import records as catalog_records
from spotultra.core.model.semantic import Model
from spotultra.core.report import palette
from spotultra.core.report.fields import Fields, Ref, field_list
from spotultra.core.report.theme import Theme
from spotultra.core.report.visuals.factory import VisualFactory


@dataclass(frozen=True)
class CatalogVisual:
    model: Model
    bound: Catalog
    library: dict
    entry: dict
    report: dict
    definition: dict
    refs: dict[str, list[Ref]]
    members: dict[str, list[str | bool | int | float]]
    factory: VisualFactory


def catalog_visual(root, identity) -> CatalogVisual:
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
    return CatalogVisual(
        model=model,
        bound=bound,
        library=library,
        entry=entry,
        report=report,
        definition=definition,
        refs=refs,
        members=members,
        factory=factory,
    )


def _members(data_type):
    return {
        "string": ["One", "Two"],
        "boolean": [False, True],
        "int64": [1, 2],
        "double": [1.25, 2.5],
        "decimal": [1.25, 2.5],
        "dateTime": ["2025-01-01T00:00:00", "2025-02-01T00:00:00"],
    }[data_type]
