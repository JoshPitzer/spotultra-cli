from pathlib import Path

from ...core import datasource, raw, requirement
from ...core.catalog import roots as catalog_roots
from ...errors import ProjectError


def run(action: str | None, requirement_id: str | None, file: str | None, text: str | None):
    root = catalog_roots.resolve(None, Path.cwd())
    if action is None:
        return requirement.listing(root)
    if action == "new":
        result = requirement.create(root)
        result["next"] = f'add what the user handed over with `spotultra requirement add {result["requirement"]} --file <path>` or `--text "<their words>"`'
        return result
    if not requirement_id:
        raise ProjectError(f"requirement {action} needs the requirement id; `spotultra requirement` lists them")
    home = requirement.locate(root, requirement_id)
    if action == "add":
        if bool(file) == bool(text):
            raise ProjectError("requirement add takes exactly one of --file <path> (a document) or --text <words> (what the user said)")
        others = {**datasource.elsewhere(root), **{f"requirement {h.name}": h for h in requirement.homes(root)}}
        return raw.add_document(home, file, others) if file else raw.add_transcript(home, text, others)
    return requirement.check(home, root)


def register(command) -> None:
    c = command("requirement", project=False)
    c.arg("action", nargs="?", choices=["new", "add", "check"])
    c.arg("id", nargs="?")
    c.arg("--file")
    c.arg("--text")


def invoke(args):
    return run(args.action, args.id, args.file, args.text)
