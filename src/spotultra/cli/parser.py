import argparse

from .. import config, help
from ..commands.setup import capabilities
from ..commands.shared.session import vocabulary
from . import registry, render

EXCHANGE = ("authorized", "approved")


class _TopLevel(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        print(render.render(capabilities.run(), namespace))
        parser.exit()


class Command:
    def __init__(self, parser: argparse.ArgumentParser, name: str, help_text: str | None):
        self.parser = parser
        self.name = name
        self.help_text = help_text
        self.arguments: list[argparse.Action] = []

    def _add_argument(self, *flags: str, **kwargs) -> None:
        self.arguments.append(self.parser.add_argument(*flags, **kwargs))

    def arg(self, *flags: str, words: dict | None = None, **kwargs) -> None:
        key = kwargs.pop("key", None) or max(flags, key=len)
        text = help.argument(self.name, key)
        self._add_argument(*flags, help=text.format(**words) if words else text, **kwargs)

    def replace(self, flag: bool = False) -> None:
        extra = {"nargs": "?", "const": True} if flag else {}
        self._add_argument(
            vocabulary.option("replace"),
            action="append",
            default=[],
            metavar=vocabulary.exchange_texts()["metavars"]["replace"],
            help=help.option("replace"),
            **extra,
        )

    def defaults(self, **values) -> None:
        self.parser.set_defaults(**values)

    def describe(self, lines: list[str] | None = None) -> None:
        texts = help.command(self.name)
        if lines is None:
            self.parser.description = texts["help"]
            return
        self.parser.formatter_class = argparse.RawDescriptionHelpFormatter
        self.parser.description = config.listed([texts.get("description", ""), config.listed(lines)])


def _factory(sub, handler, commands: list[Command]):
    def command(name: str, project: bool = True, model: bool = False, logged: bool = True, renderer=None, exchange: bool = False) -> Command:
        help_text = help.command(name).get("help")
        registered = Command(sub.add_parser(name, help=help_text), name, help_text)
        registered.defaults(catalog_project_scope=project, handler=handler, logged=logged, renderer=renderer)
        options = vocabulary.exchange_texts()["options"]
        registered._add_argument(vocabulary.option("json"), action="store_true", default=argparse.SUPPRESS, help=help.option("json"))
        registered._add_argument(*options["project"], default=".", help=help.option("project") if project else argparse.SUPPRESS)
        if model:
            registered._add_argument(vocabulary.option("model"), help=help.option("model"))
        if exchange:
            for flag in EXCHANGE:
                registered._add_argument(vocabulary.option(flag), action="store_true", help=help.option(vocabulary.option(flag).lstrip("-")))
        commands.append(registered)
        return registered

    return command


def _build() -> tuple[argparse.ArgumentParser, list[Command]]:
    root = argparse.ArgumentParser(prog="spotultra", description=help.root().get("description"), add_help=False)
    root.add_argument(*vocabulary.exchange_texts()["options"]["help"], action=_TopLevel, nargs=0, help=help.option("help"))
    root.add_argument(vocabulary.option("json"), action="store_true", help=help.option("json"))
    sub = root.add_subparsers(dest="command")
    commands: list[Command] = []
    for modules in registry.CATEGORIES.values():
        for module in modules:
            module.register(_factory(sub, module.invoke, commands))
    return root, commands


def build() -> argparse.ArgumentParser:
    root, _ = _build()
    return root


def registered_commands() -> list[Command]:
    _, commands = _build()
    return commands
