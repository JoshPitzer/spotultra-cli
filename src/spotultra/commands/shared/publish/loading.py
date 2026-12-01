from .... import config, datafiles
from ....core import settings
from ....core.catalog.layout import MODEL_KIND, REPORT_KIND
from ....core.model import spec as model_spec
from ....core.model.semantic import Model
from ....core.project import MODEL_FILE, REPORT_FILE, Project
from ....core.report import writer as report_writer
from ....exchange import runs
from .. import catalog_context, target
from .navigation import model_source


def load_model(project: Project) -> tuple[Model, list[str]]:
    target.refuse_model_commands(project, MODEL_FILE)
    rules = settings.rules(catalog_context.root(project), project.report_template)
    return model_spec.load(project.path(MODEL_FILE), model_source(project), rules=rules, name=model_name(project))


def load_report(project: Project) -> dict:
    spec = report_writer.load(project.path(REPORT_FILE))
    key = config.data(*datafiles.PROJECT_SPEC_KEYS)[REPORT_FILE]["name"]
    if project.report_only and key not in spec:
        spec[key] = catalog_context.item(REPORT_KIND, catalog_context.root(project), project.name, project.requirement)
    return spec


def model_for_report(project: Project, work: target.Work, also: list[runs.Ask] | None = None) -> tuple[Model, target.ModelTarget | None, list]:
    if project.report_only:
        found = target.resolve(project)
        model, answers = work.shape(found, also)
        return model, found, answers
    return load_model(project)[0], None, work.round(also) if also else []


def parse_model(project: Project, name: str | None = None) -> tuple[Model, list[str], list[str], dict]:
    rules = settings.rules(catalog_context.root(project), project.report_template)
    return model_spec.parse(project.path(MODEL_FILE), model_source(project), rules=rules, name=model_name(project) if name is None else name)


def model_name(project: Project) -> str:
    return catalog_context.item(MODEL_KIND, catalog_context.root(project), project.name, project.requirement)
