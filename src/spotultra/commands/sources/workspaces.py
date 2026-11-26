from ...exchange import layout
from ..shared import workspaces


def run(name: str) -> dict:
    return workspaces.lookup(name)


def register(command) -> None:
    c = command("workspaces", project=False)
    c.arg(layout.names()["arguments"]["name"])


def invoke(args):
    return run(getattr(args, layout.names()["arguments"]["name"]))
