from pathlib import Path

from ....core import connection
from ....core.project import WORK_DIR, Project
from ....exchange import layout, runs
from ...shared import state, target
from ...shared.session.authorization import RequirementAuthorized, Unheld
from ...shared.session.command_run import arguments, options


def connection_work(root: Path, connection_id: str, args, parent: Path | None = None) -> target.Work:
    folder = connection.home(root, connection_id)

    def forget(kind: str) -> None:
        state.forget_kind(_holder(folder), kind)

    held = RequirementAuthorized(parent) if parent else Unheld()
    subject = layout.connection_subject(connection_id, folder / WORK_DIR)
    return target.Work(runs.Run(subject, args.command, arguments(args), options(args, None), held, forget))


def _holder(folder: Path) -> Project:
    return Project(folder, folder.name, "")
