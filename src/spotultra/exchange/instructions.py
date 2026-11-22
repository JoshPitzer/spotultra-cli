import json
import shlex
import sys
from pathlib import Path

from .. import config
from ..errors import NeedsMcp, NeedsUser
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
    valued = {flags["run_id"], *flags["project"]}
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


def placeholder(step: int, role: str) -> dict:
    keys = layout.tools()["placeholder"]
    return {keys["from_step"]: step, keys["value"]: layout.tools()["values"][role]}


def then(words: list, run_id: str | None, first_step: int | None) -> list:
    return [*words, _flags()["run_id"], run_id if run_id is not None else placeholder(first_step or 1, "run_id")]


def authorized(words: list, run_id: str | None, approved: bool = False) -> list:
    flags = _flags()
    return [*words, flags["authorized"], *([flags["approved"]] if approved else []), *([flags["run_id"], run_id] if run_id is not None else [])]


def _shown(words: list) -> str:
    shown = layout.texts()["needs_mcp"]["run_id_word"]
    return shlex.join([w if isinstance(w, str) else shown.format(step=w[layout.tools()["placeholder"]["from_step"]]) for w in words])


def _arguments(arguments: dict) -> str:
    return json.dumps(arguments, sort_keys=True) if arguments else layout.texts()["needs_mcp"]["no_arguments"]


def needs_mcp(subject: layout.Subject, run_id: str | None, start_token: str, steps: list[dict], wait_seconds: int | None, command: list) -> NeedsMcp:
    keys = layout.texts()["instruction"]
    words = layout.texts()["needs_mcp"]
    server = layout.tools()["server"]
    lines = []
    for step in steps:
        template = words["status_line"] if step.get("of") else words["step_line"]
        lines.append(template.format(step=step["step"], tool=step["tool"], of=step.get("of") or "", arguments=_arguments(step["arguments"])))
    calls = words["first_call"].format(start_token=start_token, step=steps[0]["step"]) if run_id is None else words["carry_on"].format(run_id=run_id)
    filled = words["text"].format(
        wait=words["wait"].format(seconds=wait_seconds) if wait_seconds else "",
        server=server,
        subject=json.dumps(subject.value, sort_keys=True),
        calls=calls,
        steps=config.listed(lines),
        then=_shown(command),
    )
    content = {
        keys["subject"]: subject.value,
        keys["run_id"]: run_id,
        **({keys["start_token"]: start_token} if run_id is None else {}),
        keys["steps"]: [{keys["step"]: s["step"], keys["server"]: server, keys["tool"]: s["tool"], keys["arguments"]: s["arguments"]} for s in steps],
        **({keys["wait_seconds"]: wait_seconds} if wait_seconds else {}),
        keys["then"]: command,
        keys["text"]: filled.strip() + "\n",
    }
    return NeedsMcp(layout.texts()["keys"]["needs_mcp"], content, content[keys["text"]])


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
