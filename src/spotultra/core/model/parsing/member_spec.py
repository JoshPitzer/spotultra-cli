import re

from ....errors import SpecError
from ... import dax, specyaml
from ..semantic import Measure, Relationship
from . import terms


def parsed_measure(spec, names: list[str], warnings: list[str], errors: specyaml.Errors, parent, index: int) -> Measure | None:
    if not isinstance(spec, dict) or "name" not in spec or "expr" not in spec:
        errors.add(parent, index, f"measure {spec}: needs name and expr")
        return None
    unknown = specyaml.unknown_keys(spec, terms.MEASURE_KEYS)
    for message in unknown:
        errors.add(parent, index, f"measure {spec['name']}: {message}")
    if unknown:
        return None
    name = specyaml.raw(spec, "name")
    try:
        expr = dax.quote_tables(str(spec["expr"]), names)
    except SpecError as e:
        errors.add(parent, index, f"measure {name}: {e}")
        return None
    if re.search(r"\+\s*0\s*$", expr.strip()):
        warnings.append(f"measure '{name}' ends with + 0: never blank, so visuals mixing dimension tables cross-join")
    return Measure(**{**spec, "name": name, "expr": expr})


def parsed_relationship(text, errors: specyaml.Errors, parent, index: int) -> Relationship | None:
    match = terms.RELATIONSHIP.match(text) if isinstance(text, str) else None
    if not match:
        errors.add(parent, index, f"relationship '{text}': use 'Many[Column] -> One[Column]', '<->' for both directions, ' inactive' suffix")
        return None
    a, ac, arrow, b, bc, inactive = match.groups()
    return Relationship(_unquoted(a), ac, _unquoted(b), bc, active=not inactive, both_directions=arrow == "<->")


def _unquoted(table: str) -> str:
    table = table.strip()
    return table[1:-1].replace("''", "'") if len(table) > 1 and table[0] == table[-1] == "'" else table
