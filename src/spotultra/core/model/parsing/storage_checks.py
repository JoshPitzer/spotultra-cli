from .... import config
from ... import dax, mcode, specyaml
from ..semantic import Model, Table
from . import terms


def check(model: Model, spec: dict, errors: specyaml.Errors, warnings: list[str]) -> None:
    words, texts = terms.storage(), terms.texts()["model"]
    lake, tables = words["direct_lake"], spec[terms.keys()["tables"]]
    read = {t.name: _source(t.expression, model.expressions, lake["sources"], frozenset()) for t in model.tables if t.mode == words["modes"]["direct_lake"]}
    single = next(((name, found) for name, found in read.items() if found and found[0] in lake["single_source"]), None)
    _entity_queries(model, tables, errors)
    _lake_columns(model, tables, read, errors)
    for t in model.tables:
        named = _lakes(t, read)
        if any(read[n][0] in lake["calculated_refused"] for n in named):
            errors.add(tables, t.name, texts["lake_calculated"].format(table=t.name, tables=terms.listed(named)))
        elif any(read[n][0] in lake["calculated_warned"] for n in named):
            warnings.append(texts["lake_calculated_warned"].format(table=t.name, tables=config.listed(named)))
        if single is None or t.dax is not None or t.fields is not None or t.name == single[0]:
            continue
        found = read.get(t.name)
        if t.name not in read:
            mode = t.mode or words["modes"][words["kinds"][terms.keys()["m"]]["mode"]]
            errors.add(tables, t.name, texts["lake_mixed"].format(table=t.name, mode=mode, lake=single[0]))
        elif found is not None and found[0] != single[1][0]:
            errors.add(tables, t.name, texts["lake_mixed"].format(table=t.name, mode=texts["lake_flavours"][found[0]], lake=single[0]))
        elif found is not None and found != single[1]:
            errors.add(tables, t.name, texts["lake_source"].format(table=t.name, lake=single[0], expression=t.expression))


def _lake_columns(model: Model, tables: dict, read: dict, errors: specyaml.Errors) -> None:
    keys, texts = terms.keys(), terms.texts()["model"]
    for t in model.tables:
        given = (tables.get(t.name) or {}).get(keys["columns"]) or {} if t.name in read else {}
        for c in t.columns:
            if c.expr and c.name in given:
                labelled = isinstance(given[c.name], dict) and keys["labels"] in given[c.name]
                errors.add(given, c.name, texts["lake_labels" if labelled else "lake_column"].format(table=t.name, column=c.name))


def _entity_queries(model: Model, tables: dict, errors: specyaml.Errors) -> None:
    words, texts = terms.storage(), terms.texts()["model"]
    refused = words["entity_direct_query"]["refused"]
    for t in model.tables:
        found = _source(t.expression, model.expressions, dict(zip(refused, refused, strict=True)), frozenset()) if t.entity else None
        if found is not None and t.mode == words["modes"]["direct_query"]:
            errors.add(tables, t.name, texts["entity_direct_query"].format(table=t.name, function=found[0], expression=t.expression))


def _source(name: str | None, expressions: dict[str, str], sources: dict, seen: frozenset) -> tuple[str, str] | None:
    text = expressions.get(name) if name is not None else None
    if text is None or name in seen:
        return None
    named = mcode.references(str(text))
    flavour = next((sources[f] for f in sorted(named) if f in sources), None)
    if flavour is not None:
        return flavour, str(text).strip()
    return next((found for r in sorted(named) if (found := _source(r, expressions, sources, seen | {name}))), None)


def _lakes(t: Table, read: dict) -> list[str]:
    if t.dax is None:
        return []
    quoted = {text.casefold() for _, _, text in dax.tokens(t.dax)}
    return [name for name, found in read.items() if found and dax.table(name).casefold() in quoted]
