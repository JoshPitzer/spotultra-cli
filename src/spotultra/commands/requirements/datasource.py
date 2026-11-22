from ... import config
from ...core import datasource, raw, requirement
from ...core.catalog import roots as catalog_roots
from ...errors import ProjectError

NAME = "data-source"
TEXTS = ("help", "commands", "data-source.yaml")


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
    file: str | None,
    text: str | None,
    no_connection: bool = False,
):
    root = catalog_roots.catalog_root()
    if action is None:
        return datasource.listing(root, catalog_roots.tenant(required=False))
    if action == "new":
        result = datasource.create(root, *_answers((name or "").strip(), (kind or "").strip()), aliases, about, no_connection)
        result["next"] = f'add what the user handed over about it with `spotultra data-source add "{result["name"]}" --file <path>` or `--text "<their words>"`'
        return result
    home = datasource.locate(root, reference or "")
    if action == "check":
        return datasource.check(home)
    if bool(file) == bool(text):
        raise ProjectError("data-source add takes exactly one of --file <path> (a document) or --text <words> (what the user said)")
    others = {**datasource.elsewhere(root), **{f"requirement {h.name}": h for h in requirement.homes(root)}}
    return raw.add_document(home, file, others) if file else raw.add_transcript(home, text, others)


def register(command) -> None:
    c = command(NAME, project=False)
    c.arg("action", nargs="?", choices=["new", "add", "check"])
    c.arg("data_source", nargs="?", metavar="data-source", key="data-source")
    c.arg("--name")
    c.arg("--kind", words=suggestions())
    c.arg("--no-connection", action="store_true")
    c.arg("--alias", action="append")
    c.arg("--about")
    c.arg("--file")
    c.arg("--text")


def invoke(args):
    return run(args.action, args.data_source, args.name, args.kind, args.alias, args.about, args.file, args.text, args.no_connection)
