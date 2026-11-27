from ....core.project import Project
from ...shared import target
from ...shared.session import command_run, opening
from . import collection, publication


def run(project: Project, work: target.Work, ship_result: dict | None = None, gathered: dict | None = None) -> dict:
    return publication.write(project, gathered or collection.gather(project, work), ship_result)


def register(command) -> None:
    command("evidence", exchange=True)


def invoke(args):
    project = opening.open_project(args.project)
    return run(project, target.Work(command_run.project_run(project, args), project.report_only))
