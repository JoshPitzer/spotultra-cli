from pathlib import Path

from ...core import connection
from ...core.project import PROJECT_FILE, Project
from ...errors import ProjectError
from ...exchange import instructions, layout, runs
from ..shared import target
from ..shared.publish import invocation, planning


def run(project: Project, work: target.Work, model: str | None = None) -> list[dict]:
    return planning.connection_plan(project, work, model)


def _summary(entry: dict) -> dict:
    members, keys = layout.names()["members"], layout.names()["tenant_connections"]
    details = entry.get(members["connection_details"]) or {}
    return {
        keys["connection_id"]: entry.get(members["connection_id"]),
        keys["name"]: entry.get(members["connection_name"]),
        keys["connectivity"]: entry.get(members["connectivity"]),
        keys["credential"]: connection.credential(entry),
        keys["type"]: details.get(members["details_type"]),
        keys["path"]: details.get(members["details_path"]),
    }


def tenant() -> list[dict]:
    found = runs.read("connections").answer(layout.names()["downloads"]["connection_list"]) or []
    return [_summary(entry) for entry in found if isinstance(entry, dict)]


def register(command) -> None:
    c = command("connections", model=True, exchange=True)
    c.arg(instructions.option("tenant"), action="store_true")


def invoke(args):
    if getattr(args, instructions.dest("tenant")):
        return tenant()
    if not (Path(args.project) / PROJECT_FILE).is_file():
        raise ProjectError(instructions.text("connections_outside"))
    project, work = invocation.project_work(args)
    return run(project, work, args.model)
