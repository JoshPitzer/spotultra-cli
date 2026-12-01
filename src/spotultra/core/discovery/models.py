import itertools
import re

from .. import library, mcode
from ..model.semantic import Column, Model, Table

_KEYS = library.spec_keys()["discovery"]
COLUMNS = _KEYS["columns"]
TABLES, FRESHNESS, SCHEMA, ROWS, VALUES, TIMES, PAIRS = (_KEYS["tables"][k] for k in ("list", "freshness", "schema", "rows", "values", "times", "pairs"))
PARENT_KEYS = _KEYS["parent_keys_table"]
PROFILE_TABLES = tuple(_KEYS["tables"].values())
CONTRIBUTIONS = tuple(_KEYS["profiled"])


def generated(source: dict, count: int = 0) -> tuple[dict[str, str], list[str]]:
    expressions = source.get("expressions") or {}
    texts = [*expressions.values(), *(v for v in source.values() if isinstance(v, str))]
    taken = {n.casefold() for n in expressions} | {n.casefold() for text in texts for n in re.findall(_KEYS["identifier"], text)}
    named = {}
    for key, name in _KEYS["generated"].items():
        named[key] = next(c for c in _candidates(name) if c.casefold() not in taken)
        taken.add(named[key].casefold())
    base = next(b for b in _candidates(_KEYS["positional"]) if not {_numbered(b, n).casefold() for n in range(count)} & taken)
    return named, [_numbered(base, n) for n in range(count)]


def _candidates(name: str):
    return (_numbered(name, n) if n else name for n in itertools.count())


def _numbered(name: str, n: int) -> str:
    return _KEYS["generated_name"].format(name=name, n=n)


def _m(key: str, named: dict, **values) -> str:
    return _KEYS["m"][key].format(g=named, c=COLUMNS, **values).strip()


def _empty(columns: dict) -> str:
    m = _KEYS["m"]
    return m["empty"].format(fields=m["field_separator"].join(m["field"].format(name=COLUMNS[k], type=_KEYS["m_types"][t]) for k, t in columns.items()))


def _columns(columns: dict) -> list[Column]:
    return [Column(COLUMNS[k], t) for k, t in columns.items()]


def list_columns(source: dict) -> list[str]:
    return source.get(library.spec_keys()["spotultra.yaml"]["list_columns"]) or [COLUMNS["name"]]


def kind_column(column: str) -> str:
    return _KEYS["kind_column"].format(column=column)


def _listing(source: dict, named: dict) -> list[Table]:
    columns, m = list_columns(source), _KEYS["m"]
    added = named["list"]
    for c in columns:
        added = _m("kind_added", named, table=added, kind=mcode.text(kind_column(c)), column=mcode.text(c))
    texts = m["field_separator"].join(_m("text_pair", named, column=mcode.text(c)) for c in columns)
    listed = _m("listed", named, added=added, texts=texts)
    tables = [Table(TABLES, listed, [Column(c) for c in [*columns, *(kind_column(c) for c in columns)]])]
    freshness_m = library.spec_keys()["spotultra.yaml"]["freshness_m"]
    if source.get(freshness_m):
        tables.append(Table(FRESHNESS, source[freshness_m], [Column(n, t) for n, t in _KEYS["freshness_columns"].items()]))
    return tables


def listing(name: str, source: dict) -> Model:
    named, _ = generated(source)
    return Model(name, _listing(source, named), _listed(source, named))


def _listed(source: dict, named: dict) -> dict:
    list_m = library.spec_keys()["spotultra.yaml"]["list_m"]
    return {**source["expressions"], named["list"]: source[list_m].strip(), **{named[k]: _m(k, named) for k in _KEYS["listing_helpers"]}}


def profiling(name: str, source: dict, sample_rows: int | None, listed: list[dict], filled: list[str], parent_keys: tuple = ()) -> Model:
    named, items = generated(source, len(listed))
    entries = _KEYS["m"]["separator"].join(
        _m("entry", named, position=p, name=mcode.text(row.get(COLUMNS["name"])), expression=items[p]) for p, row in enumerate(listed)
    )
    profile_text = _m("profile_text", named)
    profiled, guard = _KEYS["profiled"], _KEYS["guard"]
    expressions = {
        **_listed(source, named),
        **{items[p]: m.strip() for p, m in enumerate(filled)},
        named["items"]: _m("items", named, entries=entries),
        named["sampled"]: _m("sampled_rows", named, sample=int(sample_rows)) if sample_rows else _m("sampled", named),
        **{named[k]: _m(k, named) for k in _KEYS["helpers"]},
        **{named[kind]: _m(kind, named, empty=_empty(columns), profile_text=profile_text) for kind, columns in profiled.items()},
    }
    tables = [
        *_listing(source, named),
        *(
            Table(
                _KEYS["tables"][kind],
                _m("guarded", named, guarded=_empty(columns | guard), function=named[kind], contribution=mcode.text(kind)),
                _columns(columns | guard),
            )
            for kind, columns in profiled.items()
        ),
    ]
    if parent_keys:
        columns = {key: profiled["values"][key] for key in ("item", "column", "value")}
        empty = _empty(columns)
        entries = []
        for position, column in parent_keys:
            args = {"position": position, "column": mcode.text(column), "empty": empty}
            projection = _m("parent_projection", named, **args)
            entries.append(_m("parent_values", named, expression=items[position], profile_text=profile_text, projection=projection, **args))
        table = _m("parent_table", named, empty=empty, entries=_KEYS["m"]["separator"].join(entries))
        tables.append(Table(PARENT_KEYS, table, _columns(columns)))
    return Model(name, tables, expressions)
