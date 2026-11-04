from pathlib import Path

from ..core import catalog, datasource, raw, requirement
from ..errors import ProjectError

KINDS = datasource.KINDS


def run(
    action: str | None,
    reference: str | None,
    name: str | None,
    kind: str | None,
    aliases: list[str] | None,
    about: str | None,
    file: str | None,
    text: str | None,
):
    root = catalog.resolve(None, Path.cwd())
    if action is None:
        return datasource.listing(root)
    if action == "new":
        result = datasource.create(root, name or "", kind or "", aliases, about)
        result["next"] = f'add what the user handed over about it with `spotultra data-source add "{result["name"]}" --file <path>` or `--text "<their words>"`'
        return result
    home = datasource.locate(root, reference or "")
    if action == "check":
        return datasource.check(home)
    if bool(file) == bool(text):
        raise ProjectError("data-source add takes exactly one of --file <path> (a document) or --text <words> (what the user said)")
    others = {**datasource.elsewhere(root), **{f"requirement {h.name}": h for h in requirement.homes(root)}}
    return raw.add_document(home, file, others) if file else raw.add_transcript(home, text, others)
