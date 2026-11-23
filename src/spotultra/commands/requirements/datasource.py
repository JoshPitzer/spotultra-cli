from pathlib import Path

from ... import config
from ...core import datasource, raw, requirement
from ...core.catalog import roots as catalog_roots
from ...errors import ProjectError
from ...exchange import instructions, layout

NAME = "data-source"
TEXTS = ("help", "commands", "data-source.yaml")
MESSAGES = ("messages", "requirements.yaml")


def texts() -> dict:
    return config.data(*TEXTS)


def suggestions() -> dict:
    found = texts()
    return {"kinds": found["separator"].join(found["kinds"])}


def ask() -> str:
    return str(texts()["ask"]).format(**suggestions())


def _answers(name: str, kind: str) -> tuple[str, str]:
    missing = "answers" if not (name or kind) else "name" if not name else "kind" if not kind else None
    if missing:
        raise ProjectError(str(texts()["refusals"][missing]).format(ask=ask()))
    return name, kind


def run(
    action: str | None,
    reference: str | None,
    name: str | None,
    kind: str | None,
    aliases: list[str] | None,
    about: str | None,
    file: str | list[str] | None,
    text: str | None,
    no_connection: bool = False,
):
    root = catalog_roots.catalog_root()
    if action is None:
        return datasource.listing(root, catalog_roots.tenant(required=False))
    actions = layout.names()["actions"]
    if action == actions["new"]:
        result = datasource.create(root, *_answers((name or "").strip(), (kind or "").strip()), aliases, about, no_connection)
        result[layout.names()["result"]["next"]] = config.data(*MESSAGES)["data_source"]["next_new"].format(name=result["name"])
        return result
    home = datasource.locate(root, reference or "")
    texts = config.data(*MESSAGES)
    files = [file] if isinstance(file, str) else list(file or [])
    if bool(files) == bool(text):
        raise ProjectError(texts["data_source"]["file_or_text"])
    others = {**datasource.elsewhere(root), **{texts["requirement"]["label"].format(name=h.name): h for h in requirement.homes(root)}}
    if not files:
        return raw.add_transcript(home, text, others)
    if len(files) == 1 and Path(files[0]).expanduser().is_file():
        return raw.add_document(home, files[0], others)
    return raw.add_documents(home, files, others)


def register(command) -> None:
    names = layout.names()
    actions = names["actions"]
    c = command(NAME, project=False)
    c.arg(names["arguments"]["action"], nargs="?", choices=[actions["new"], actions["add"]])
    c.arg("data_source", nargs="?", metavar="data-source", key="data-source")
    c.arg(instructions.option("name"))
    c.arg(instructions.option("kind"), words=suggestions())
    c.arg(instructions.option("no_connection"), action="store_true")
    c.arg(instructions.option("alias"), action="append")
    c.arg(instructions.option("about"))
    c.arg(instructions.long_option("file"), action="append")
    c.arg(instructions.option("text"))


def invoke(args):
    return run(
        getattr(args, layout.names()["arguments"]["action"]),
        args.data_source,
        getattr(args, instructions.dest("name")),
        getattr(args, instructions.dest("kind")),
        getattr(args, instructions.dest("alias")),
        getattr(args, instructions.dest("about")),
        getattr(args, instructions.dest("file")),
        getattr(args, instructions.dest("text")),
        getattr(args, instructions.dest("no_connection")),
    )
