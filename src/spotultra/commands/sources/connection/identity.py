from dataclasses import dataclass

from ....core import connection
from ....errors import ProjectError
from ....exchange import layout, outcomes
from ...shared import target
from . import messages


@dataclass(frozen=True)
class Read:
    workspace: str
    answer: outcomes.Answers


def needed(credential: str | None) -> bool:
    return credential == layout.names()["credential_types"]["workspace_identity"]


def refuse(stored: dict, read: Read) -> None:
    credential = connection.stored_credential(stored)
    if needed(credential):
        _refuse(stored, read, credential)


def _refuse(stored: dict, read: Read, credential: str) -> None:
    names = layout.names()
    members, keys = names["members"], names["connection_record"]
    found = read.answer.answer(names["downloads"]["workspace"]) or {}
    if found.get(members["workspace_identity"]):
        return
    record = stored.get(keys["connection"]) or {}
    raise ProjectError(
        messages.texts()["identity_missing"].format(
            connection=stored.get(keys["connection_id"]),
            name=record.get(members["connection_name"]),
            credential=credential,
            workspace=target.workspace_name(read.answer) or read.workspace,
            id=read.workspace,
        )
    )


def check(work: target.Work, stored: dict, workspace: str, known: Read | None = None) -> Read | None:
    credential = connection.stored_credential(stored)
    if not needed(credential):
        return known
    found = known if known is not None and known.workspace == workspace else Read(workspace, work.round([target.workspace_ask(workspace)])[0])
    _refuse(stored, found, credential)
    return found
