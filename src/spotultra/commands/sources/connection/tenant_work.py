from pathlib import Path

from ....core import connection, raw
from ....core.project import WORK_DIR, Project
from ....exchange import layout, runs
from ...shared import state, target
from ...shared.session.authorization import Authorized
from ...shared.session.command_run import arguments


def connection_work(root: Path, connection_id: str, args) -> target.Work:
    folder = connection.home(root, connection_id)
    record = folder / connection.RECORD_FILE

    def read() -> dict:
        return raw.read_json(record) if record.is_file() else {}

    def write(values: dict) -> None:
        raw.write_json(record, {**read(), **values})

    def forget(kind: str) -> None:
        state.forget_kind(_holder(folder), kind)

    subject = layout.connection_subject(connection_id, folder / WORK_DIR)
    return target.Work(runs.Run(subject, args.command, arguments(args), runs.options(args, None), Authorized(read, write), forget))


def _holder(folder: Path) -> Project:
    return Project(folder, folder.name, "")
