from ...core.project import Project
from ...service import powerbi
from ..shared import publish, session, target


def run(project: Project, model: str | None = None) -> dict:
    target.refuse_model_commands(project, "refresh")
    return powerbi.refresh(*publish.deployed(project, model))


def register(command) -> None:
    command("refresh", model=True)


def invoke(args):
    return run(session.open_project(args.project), args.model)
