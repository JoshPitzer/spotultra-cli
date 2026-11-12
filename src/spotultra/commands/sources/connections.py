from ...core.project import Project
from ..shared import connect, publish, session


def run(project: Project | None = None, model: str | None = None, name: str | None = None, kind: str | None = None, details: str | None = None) -> list[dict]:
    if project is None:
        return connect.available(name, kind, details)
    return publish.connection_plan(project, model)


def register(command) -> None:
    c = command("connections", model=True)
    c.arg("--name")
    c.arg("--type")
    c.arg("--details")


def invoke(args):
    if args.model:
        return run(session.open_project(args.project), args.model)
    return run(name=args.name, kind=args.type, details=args.details)
