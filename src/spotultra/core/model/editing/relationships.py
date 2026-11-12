from ....errors import SpecError
from ..parsing.terms import RELATIONSHIP
from . import references


def _ends(text) -> tuple[tuple, str, bool]:
    match = RELATIONSHIP.match(text) if isinstance(text, str) else None
    if not match:
        raise SpecError(f"'{text}': write 'Many[Column] -> One[Column]', '<->' for both directions, ' inactive' suffix")
    a, ac, arrow, b, bc, inactive = match.groups()
    return (a.strip().casefold(), ac.casefold(), b.strip().casefold(), bc.casefold()), arrow, bool(inactive)


def _related(model: dict, text) -> tuple[list, int | None]:
    key = _ends(text)[0]
    lines = model.get("relationships") or []
    found = [i for i, line in enumerate(lines) if isinstance(line, str) and RELATIONSHIP.match(line) and _ends(line)[0] == key]
    return lines, found[0] if found else None


def _missing(lines: list, text) -> SpecError:
    return SpecError(f"no relationship '{text}'; relationships: {'; '.join(map(str, lines)) or 'none'}")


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
    if i is not None:
        raise SpecError(f"'{lines[i]}' exists; use activate or deactivate")
    if not isinstance(model.get("relationships"), list):
        model["relationships"] = []
    model["relationships"].append(args.strip())
    return f"added {args.strip()}"


def remove_relationship(model: dict, args) -> str:
    _ends(args)
    lines, i = _related(model, args)
    if i is None:
        raise _missing(lines, args)
    return f"removed {lines.pop(i)}"
