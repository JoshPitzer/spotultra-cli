from .... import config, datafiles
from ....core import settings
from ....core.catalog.layout import REPORT_KIND
from ....core.model import tmdl
from ....core.model.semantic import Model
from ....core.project import BUILD_DIR, REPORT_FILE, Project
from ....core.report import writer as report_writer
from ....exchange import layout
from .. import catalog_context, target
from .loading import load_model, model_for_report
from .member_palette import report_palette_members


def build_model(project: Project, loaded: tuple[Model, list[str]] | None = None) -> dict:
    model, warnings = loaded or load_model(project)
    folder = tmdl.write(model, project.path(BUILD_DIR))
    keys = layout.names()["result"]
    return {
        keys["folder"]: str(folder),
        keys["tables"]: len(model.tables),
        **model.counts(),
        keys["relationships"]: len(model.relationships),
        keys["warnings"]: warnings,
    }


def build_report(
    project: Project,
    work: target.Work,
    model: Model | None = None,
    bound: target.ModelTarget | None = None,
    workspace_name: str = "",
    members: dict | None = None,
) -> dict:
    if model is None:
        model, bound, _ = model_for_report(project, work)
    spec = report_writer.load(project.path(REPORT_FILE))
    if project.report_only:
        spec.setdefault(
            config.data(*datafiles.PROJECT_SPEC_KEYS)["report.yaml"]["name"],
            catalog_context.item(REPORT_KIND, catalog_context.root(project), project.name, project.requirement),
        )
    names = layout.names()
    data_source = names["xmla_source"].format(endpoint=config.get("cloud", "powerbi_xmla"), workspace=workspace_name)
    template = settings.report_template(catalog_context.root(project), project.theme, project.report_template)
    if members is None:
        members = report_palette_members(project, spec, model, template, work, bound)
    model_id = bound.model_id if bound is not None and workspace_name else None
    result = report_writer.write(
        spec, model, project.path(BUILD_DIR), template, data_source, model_id, project.path(REPORT_FILE), project.theme, palette_members=members
    )
    folder = names["result"]["folder"]
    return {**result, folder: str(result[folder])}
