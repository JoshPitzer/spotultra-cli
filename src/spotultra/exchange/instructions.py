import json
import shlex
import sys
from pathlib import Path

from .. import config
from ..errors import NeedsUser
from . import layout


def text(name: str, /, **values) -> str:
    return str(layout.texts()["refusals"][name]).format(**values)


def wait(key: str) -> int:
    return int(layout.texts()["waits"][key])


def program() -> str:
    return str(Path(sys.argv[0]).resolve())


def _flags() -> dict:
    return layout.texts()["options"]


def again(argv: list[str], project: Path | None) -> list:
    flags = _flags()
    valued = set(flags["project"])
    dropped = {flags["authorized"], flags["approved"]}
    words, skip = [], False
    for word in argv:
        if skip:
            skip = False
            continue
        name = word.split("=", 1)[0]
        if word in valued:
            skip = True
            continue
        if name in valued or word in dropped:
            continue
        words.append(word)
    if project is not None:
        words += [flags["project"][0], str(project)]
    return [program(), *words]


def authorized(words: list, approved: bool = False) -> list:
    flags = _flags()
    return [*words, flags["authorized"], *([flags["approved"]] if approved else [])]


def needs_user(subject: layout.Subject, workspace: str, changes: list[str], command: list) -> NeedsUser:
    keys = layout.texts()["instruction"]
    words = layout.texts()["needs_user"]
    filled = words["text"].format(
        subject=json.dumps(subject.value, sort_keys=True),
        workspace=workspace,
        changes=config.listed(words["change_line"].format(change=c) for c in changes),
        then=shlex.join(command),
    )
    content = {keys["subject"]: subject.value, keys["workspace"]: workspace, keys["then"]: command, keys["text"]: filled.strip() + "\n"}
    return NeedsUser(layout.texts()["keys"]["needs_user"], content, content[keys["text"]])


def review_read(subject: layout.Subject, workspace: str, given, notice: str) -> NeedsUser:
    keys = layout.texts()["instruction"]
    command = again(given.argv, given.project)
    command = authorized(command, approved=True) if given.authorized else [*command, option("approved")]
    shown = layout.texts()["needs_user"]["review_read"].format(notice=notice, then=shlex.join(command))
    content = {keys["subject"]: subject.value, keys["workspace"]: workspace, keys["then"]: command, keys["text"]: shown}
    return NeedsUser(layout.texts()["keys"]["needs_user"], content, shown)


def needs_workspace(kind: str, command: list, **values) -> NeedsUser:
    keys, words = layout.texts()["instruction"], layout.texts()["needs_workspace"]
    filled = words[kind].format(then=shlex.join(command), **values)
    content = {keys["then"]: command, keys["text"]: filled.strip() + "\n"}
    return NeedsUser(layout.texts()["keys"]["needs_user"], content, content[keys["text"]])


def change(role: str, **values) -> str:
    return str(layout.texts()["needs_user"]["changes"][role]).format(**values)


ARGV = "argv"


def option(role: str) -> str:
    return str(_flags()[role])


def long_option(role: str) -> str:
    flag = _flags()[role]
    return str(flag[-1] if isinstance(flag, list) else flag)


def dest(role: str) -> str:
    return long_option(role).lstrip("-").replace("-", "_")


JSON = dest("json")
