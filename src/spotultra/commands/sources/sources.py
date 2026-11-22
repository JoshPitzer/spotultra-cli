from ...core import library
from ...exchange import layout


def listing() -> list[dict]:
    keys = layout.names()["sources_listing"]
    return [
        {
            keys["template"]: name,
            keys["verified"]: bool(t.get("verified")),
            keys["params"]: layout.texts()["joins"]["list"].join(t.get("parameters") or {}),
            keys["about"]: t.get("description", ""),
        }
        for name, t in library.sources().items()
    ]


def run(name: str | None = None):
    return library.source_text(name) if name else listing()


def register(command) -> None:
    c = command("sources", project=False)
    c.arg(layout.names()["arguments"]["name"], nargs="?")


def invoke(args):
    return run(getattr(args, layout.names()["arguments"]["name"]))
