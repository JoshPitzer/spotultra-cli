import re

from .... import config, datafiles
from ....errors import SpecError
from ... import dax, specyaml
from ..semantic import Measure, Relationship
from . import terms


def parsed_measure(spec, names: list[str], warnings: list[str], errors: specyaml.Errors, parent, index: int) -> Measure | None:
    keys, texts = terms.keys(), terms.texts()["measure"]
    if not isinstance(spec, dict) or keys["name"] not in spec or keys["expr"] not in spec:
        errors.add(parent, index, texts["needs"].format(spec=spec))
        return None
    unknown = specyaml.unknown_keys(spec, terms.MEASURE_KEYS)
    for message in unknown:
        errors.add(parent, index, texts["prefixed"].format(name=spec[keys["name"]], message=message))
    if unknown:
        return None
    name = specyaml.raw(spec, keys["name"])
    try:
        expr = dax.quote_tables(str(spec[keys["expr"]]), names)
    except SpecError as e:
        errors.add(parent, index, texts["prefixed"].format(name=name, message=e))
        return None
    if re.search(config.data(*datafiles.LANGUAGES_DAX)["measure_checks"]["zero_ended"], expr.strip()):
        warnings.append(texts["zero_ended"].format(name=name))
    return Measure(**{**spec, "name": name, "expr": expr})


def parsed_relationship(text, errors: specyaml.Errors, parent, index: int) -> Relationship | None:
    match = terms.RELATIONSHIP.match(text) if isinstance(text, str) else None
    if not match:
        errors.add(parent, index, terms.texts()["relationship"]["form"].format(text=text))
        return None
    a, ac, arrow, b, bc, inactive = match.groups()
    return Relationship(_unquoted(a), ac, _unquoted(b), bc, active=not inactive, both_directions=arrow == terms.keys()["both_directions"])


def _unquoted(table: str) -> str:
    syntax = config.data(*datafiles.LANGUAGES_DAX)["syntax"]
    quote = syntax["quoted"]
    table = table.strip()
    return table[1:-1].replace(syntax["quoted_escaped"], quote) if len(table) > 1 and table[0] == table[-1] == quote else table
