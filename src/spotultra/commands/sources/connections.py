from pathlib import Path

from ...core.project import PROJECT_FILE, Project
from ...errors import ProjectError
from ...exchange import instructions
from ..shared import publish, target


def run(project: Project, work: target.Work, model: str | None = None) -> list[dict]:
    return publish.connection_plan(project, work, model)


def register(command) -> None:
    command("connections", model=True, exchange=True)


def invoke(args):
    if not (Path(args.project) / PROJECT_FILE).is_file():
        raise ProjectError(instructions.text("connections_outside"))
    project, work = publish.project_work(args)
    return run(project, work, args.model)
