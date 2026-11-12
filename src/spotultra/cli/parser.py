import argparse

from .. import help
from ..commands.setup import capabilities
from . import registry, render


class _TopLevel(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        print(render.render(capabilities.run(), namespace))
        parser.exit()


class Command:
    def __init__(self, parser: argparse.ArgumentParser, name: str):
        self.parser = parser
        self.name = name

    def arg(self, *flags: str, **kwargs) -> None:
        key = kwargs.pop("key", None) or max(flags, key=len)
        self.parser.add_argument(*flags, help=help.argument(self.name, key), **kwargs)

    def replace(self) -> None:
        self.parser.add_argument("--replace", action="store_true", help=help.option("replace"))

    def defaults(self, **values) -> None:
        self.parser.set_defaults(**values)

    def describe(self, lines: list[str] | None = None) -> None:
        texts = help.command(self.name)
        if lines is None:
            self.parser.description = texts["help"]
            return
        self.parser.formatter_class = argparse.RawDescriptionHelpFormatter
        self.parser.description = texts.get("description", "") + "\n" + "\n".join(lines)


def _factory(sub, handler):
    def command(name: str, project: bool = True, model: bool = False, logged: bool = True, unscoped=None, text=None) -> Command:
        p = sub.add_parser(name, help=help.command(name).get("help"))
        p.set_defaults(catalog_project_scope=project, handler=handler, logged=logged, unscoped=unscoped, text=text)
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help=help.option("json"))
        p.add_argument("-p", "--project", default=".", help=help.option("project") if project else argparse.SUPPRESS)
        if model:
            p.add_argument("--model", help=help.option("model"))
        return Command(p, name)

    return command


def build() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="spotultra", description=help.root().get("description"), add_help=False)
    root.add_argument("-h", "--help", action=_TopLevel, nargs=0, help=help.option("help"))
    root.add_argument("--json", action="store_true", help=help.option("json"))
    sub = root.add_subparsers(dest="command")
    for modules in registry.CATEGORIES.values():
        for module in modules:
            module.register(_factory(sub, module.invoke))
    return root
