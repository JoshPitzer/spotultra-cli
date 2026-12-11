from .. import config, help
from ..commands.shared.session import vocabulary
from . import parser


def _usage(command: parser.Command) -> list[str]:
    words = []
    for action in command.arguments:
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
        f"- `spotultra {' '.join([command.name, *_usage(command)])}`: {command.help_text}"
        for command in parser.registered_commands()
        if command.name not in CATALOG_COMMANDS
    ]
    return config.listed([*lines, ""])
