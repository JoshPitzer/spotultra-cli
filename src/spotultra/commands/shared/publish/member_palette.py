from ....core.model.semantic import Model
from ....core.project import Project
from ....core.report import theme as report_theme
from ....errors import ServiceError
from ....exchange import instructions, outcomes, requests, runs
from .. import report_members, target


def palette_queries(project: Project, spec: dict, model: Model, template: dict) -> tuple[list, requests.Queries | None]:
    look = report_theme.Theme.from_data(template["theme"], template["layout"], project.theme)
    template = {**template, "layout": look.layout}
    wanted = report_members.queries(spec, model, template)
    if not wanted:
        return [], None
    queries = requests.Queries().folders("palette")
    return [(key, queries.add("palette", query, key)[0]) for key, query in wanted], queries


def palette_members(wanted: list, answer: outcomes.Answers) -> dict:
    return report_members.values({key: answer.rows(file) for key, file in wanted})


def report_palette_members(project: Project, spec: dict, model: Model, template: dict, work: target.Work, bound: target.ModelTarget | None) -> dict:
    wanted, queries = palette_queries(project, spec, model, template)
    if queries is None:
        return {}
    if bound is None:
        bound = target.own(project)
        if bound is None:
            raise ServiceError(instructions.text("palette_unbound"))
    [answer] = work.round([runs.Ask("queries", bound.arguments(), request=queries.request(), own=bound.own)])
    return palette_members(wanted, answer)
