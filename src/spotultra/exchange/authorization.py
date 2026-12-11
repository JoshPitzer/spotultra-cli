from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .. import config
from ..errors import ProjectError
from . import instructions, layout


@dataclass(frozen=True)
class Options:
    authorized: bool
    approved: bool
    argv: list[str]
    project: Path | None


class Authorization(Protocol):
    def held(self, workspace: str) -> bool: ...

    def record(self, workspace: str) -> None: ...


def permitted(subject: layout.Subject, given: Options, authorization: Authorization | None, fresh: list) -> None:
    foreign = [a.foreign for a in fresh if a.foreign]
    if foreign and not given.approved:
        raise ProjectError(instructions.text("approval_needed", items=config.listed(foreign)))
    changing = [a for a in fresh if layout.changes(a.tool)]
    if not changing or authorization is None:
        return
    workspace = str(changing[0].arguments.get("workspace"))
    if authorization.held(workspace):
        return
    if given.authorized:
        authorization.record(workspace)
        return
    command = instructions.authorized(instructions.again(given.argv, given.project), given.approved)
    raise instructions.needs_user(subject, workspace, [a.change or layout.tool_name(a.tool) for a in changing], command)
