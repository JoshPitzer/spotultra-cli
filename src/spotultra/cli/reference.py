import argparse

from .. import config, help
from ..commands.shared.session import vocabulary
from . import parser


def _subcommands(root: argparse.ArgumentParser) -> dict[str, tuple[argparse.ArgumentParser, str]]:
    found = next(a for a in root._actions if isinstance(a, argparse._SubParsersAction))
    helps = {c.dest: c.help for c in found._choices_actions}
    return {name: (command, helps.get(name, "")) for name, command in found.choices.items()}


def _usage(command: argparse.ArgumentParser) -> list[str]:
    words = []
    for action in command._actions:
        if action.dest in ("help", vocabulary.dest("project"), vocabulary.dest("json")) or action.dest in {vocabulary.dest(role) for role in parser.EXCHANGE}:
            continue
        if not action.option_strings:
            text = "{" + ",".join(action.choices) + "}" if action.choices else action.metavar or action.dest
            words.append({"?": f"[{text}]", "+": f"{text}...", "*": f"[{text}...]"}.get(action.nargs, text))
            continue
        flag = max(action.option_strings, key=len)
        if action.nargs != 0:
            choices = list(action.choices or [])
            limit = vocabulary.exchange_names()["output"]["listed_choices"]
            metavar = " ".join(action.metavar) if isinstance(action.metavar, tuple) else action.metavar
            flag += " " + ("|".join(choices) if choices and len(choices) <= limit else (metavar or action.dest.upper()))
        words.append(flag if action.required else f"[{flag}]")
    return words


def grouped(group: str) -> set[str]:
    return {name for name in help.commands() if help.group(name) == group}


CATALOG_COMMANDS = grouped("catalog")


def text() -> str:
    texts = help.root().get("reference") or {}
    lines = [f"## {texts.get('title', '')}", "", texts.get("intro", ""), ""]
    lines += [
        f"- `spotultra {' '.join([name, *_usage(command)])}`: {help_text}"
        for name, (command, help_text) in _subcommands(parser.build()).items()
        if name not in CATALOG_COMMANDS
    ]
    return config.listed([*lines, ""])
