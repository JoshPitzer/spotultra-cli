from .... import config
from ....errors import SpecError
from ..parsing import terms
from ..parsing.terms import RELATIONSHIP
from . import references

INSTRUCTIONS_PATH = ("exchange", "instructions.yaml")


def _ends(text) -> tuple[tuple, str, bool]:
    match = RELATIONSHIP.match(text) if isinstance(text, str) else None
    if not match:
        raise SpecError(terms.texts()["edit"]["relationship_form"].format(text=text))
    a, ac, arrow, b, bc, inactive = match.groups()
    return (a.strip().casefold(), ac.casefold(), b.strip().casefold(), bc.casefold()), arrow, bool(inactive)


def _related(model: dict, text) -> tuple[list, int | None]:
    key = _ends(text)[0]
    lines = model.get(terms.keys()["relationships"]) or []
    found = [i for i, line in enumerate(lines) if isinstance(line, str) and RELATIONSHIP.match(line) and _ends(line)[0] == key]
    return lines, found[0] if found else None


def _missing(lines: list, text) -> SpecError:
    texts = terms.texts()["edit"]
    shown = config.data(*INSTRUCTIONS_PATH)["joins"]["items"].join(map(str, lines)) or texts["none"]
    return SpecError(texts["no_relationship"].format(text=text, lines=shown))


def _toggle(model: dict, text, inactive: bool) -> str:
    lines, i = _related(model, text)
    if i is None:
        raise _missing(lines, text)
    match = RELATIONSHIP.match(lines[i])
    a, ac, arrow, b, bc, _ = match.groups()
    lines[i] = references.relationship_line((a.strip(), ac), arrow, (b.strip(), bc), inactive)
    return lines[i]


def activate(model: dict, args) -> str:
    return _toggle(model, args, False)


def deactivate(model: dict, args) -> str:
    return _toggle(model, args, True)


def add_relationship(model: dict, args) -> str:
    _ends(args)
    lines, i = _related(model, args)
    texts, held = terms.texts()["edit"], terms.keys()["relationships"]
    if i is not None:
        raise SpecError(texts["relationship_exists"].format(line=lines[i]))
    if not isinstance(model.get(held), list):
        model[held] = []
    model[held].append(args.strip())
    return texts["relationship_added"].format(line=args.strip())


def remove_relationship(model: dict, args) -> str:
    _ends(args)
    lines, i = _related(model, args)
    if i is None:
        raise _missing(lines, args)
    return terms.texts()["edit"]["relationship_removed"].format(line=lines.pop(i))
