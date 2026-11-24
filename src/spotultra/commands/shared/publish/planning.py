from ....core.project import Project
from .. import connect, target


def connection_plan(project: Project, work: target.Work, model: str | None = None) -> list[dict]:
    found = target.resolve(project, model)
    sources, connections = work.round(connect.reads(found, found.workspace_id, found.own))
    return [vars(m) for m in connect.plan(sources, connections, project)]
