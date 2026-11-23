import argparse

from .. import config, help
from ..commands.setup import capabilities
from ..commands.shared import session
from . import registry, render

EXCHANGE = ("run_id", "authorized", "approved")


class _TopLevel(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        print(render.render(capabilities.run(), namespace))
        parser.exit()


class Command:
    def __init__(self, parser: argparse.ArgumentParser, name: str):
        self.parser = parser
        self.name = name

    def arg(self, *flags: str, words: dict | None = None, **kwargs) -> None:
        key = kwargs.pop("key", None) or max(flags, key=len)
        text = help.argument(self.name, key)
        self.parser.add_argument(*flags, help=text.format(**words) if words else text, **kwargs)

    def replace(self, flag: bool = False) -> None:
        extra = {"nargs": "?", "const": True} if flag else {}
        self.parser.add_argument(
            session.option("replace"),
            action="append",
            default=[],
            metavar=session.exchange_texts()["metavars"]["replace"],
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


def _factory(sub, handler):
    def command(name: str, project: bool = True, model: bool = False, logged: bool = True, renderer=None, exchange: bool = False) -> Command:
        p = sub.add_parser(name, help=help.command(name).get("help"))
        p.set_defaults(catalog_project_scope=project, handler=handler, logged=logged, renderer=renderer)
        options = session.exchange_texts()["options"]
        p.add_argument(session.option("json"), action="store_true", default=argparse.SUPPRESS, help=help.option("json"))
        p.add_argument(*options["project"], default=".", help=help.option("project") if project else argparse.SUPPRESS)
        if model:
            p.add_argument(session.option("model"), help=help.option("model"))
        if exchange:
            run_id, *flags = EXCHANGE
            p.add_argument(session.option(run_id), metavar=session.exchange_texts()["metavars"][run_id], help=help.option(session.option(run_id).lstrip("-")))
            for flag in flags:
                p.add_argument(session.option(flag), action="store_true", help=help.option(session.option(flag).lstrip("-")))
        return Command(p, name)

    return command


def build() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="spotultra", description=help.root().get("description"), add_help=False)
    root.add_argument(*session.exchange_texts()["options"]["help"], action=_TopLevel, nargs=0, help=help.option("help"))
    root.add_argument(session.option("json"), action="store_true", help=help.option("json"))
    sub = root.add_subparsers(dest="command")
    for modules in registry.CATEGORIES.values():
        for module in modules:
            module.register(_factory(sub, module.invoke))
    return root
