from ....core.project import Project
from .. import target
from ..session.command_run import project_run
from ..session.opening import open_project


def project_work(args) -> tuple[Project, target.Work]:
    project = open_project(args.project)
    return project, target.Work(project_run(project, args), project.report_only)
