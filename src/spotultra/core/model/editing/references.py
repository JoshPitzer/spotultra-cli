from .... import config
from ... import dax
from ..parsing import terms
from ..parsing.terms import RELATIONSHIP
from . import lookup

LANGUAGE_PATH = ("languages", "dax.yaml")


def _following(parts: list[tuple[str, str]], i: int) -> str:
    for kind, text in parts[i + 1 :]:
        if kind != "comment" and not (kind == "other" and text.isspace()):
            return text[0]
    return ""


def _table_token(kind: str, text: str, following: str, declared: set[str]) -> str | None:
    syntax = config.data(*LANGUAGE_PATH)["syntax"]
    if kind == "quoted":
        return text[1:-1].replace(syntax["quoted_escaped"], syntax["quoted"])
    if kind == "spaced":
        return text
    if kind != "word" or text.lower() in declared:
        return None
    return text if following in syntax["table_followers"] and (following == syntax["bracket"] or text.lower() not in dax.KEYWORDS) else None


def rewrite(expr: str, tables: list[str], on_table, on_column) -> str:
    language = config.data(*LANGUAGE_PATH)
    bracket, close, escaped = language["syntax"]["bracket"], language["references"]["close"], language["references"]["close_escaped"]
    parts = list(dax.pieces(expr, tables))
    declared = dax.variables(expr)
    out, qualifier = [], None
    for i, (kind, text) in enumerate(parts):
        if kind == "comment" or (kind == "other" and text.isspace()):
            out.append(text)
            continue
        if kind == "bracket":
            new = on_column(qualifier, text[1:-1].replace(escaped, close))
            out.append(text if new is None else bracket + new.replace(close, escaped) + close)
            qualifier = None
            continue
        following = _following(parts, i)
        name = _table_token(kind, text, following, declared)
        qualifier = name if name is not None and following == bracket else None
        new = on_table(name, kind == "quoted") if name is not None else None
        out.append(text if new is None else new)
    return "".join(out)


def rewrite_dax(model: dict, change) -> int:
    count = 0
    for owner, holder, key in _expressions(model):
        if isinstance(holder.get(key), str):
            new = change(holder[key], owner)
            count += new != holder[key]
            holder[key] = new
    return count


def _expressions(model: dict):
    keys = terms.keys()
    for m in model.get(keys["measures"]) or []:
        if isinstance(m, dict):
            yield None, m, keys["expr"]
    for name, t in lookup.tables_of(model).items():
        if not isinstance(t, dict):
            continue
        yield None, t, keys["dax"]
        yield from ((None, entry, keys["field"]) for entry in _entries(t.get(keys["fields"])))
        for m in t.get(keys["measures"]) or []:
            if isinstance(m, dict):
                yield None, m, keys["expr"]
        for c in (t.get(keys["columns"]) or {}).values():
            if isinstance(c, dict):
                yield name, c, keys["expr"]
            if isinstance(c, dict) and terms.bracketed(t) and keys["labels"] not in c:
                yield None, c, keys["from"]


def _entries(value) -> list:
    return [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []


def relink(model: dict, change) -> int:
    lines, count = model.get(terms.keys()["relationships"]) or [], 0
    for i, line in enumerate(lines):
        match = RELATIONSHIP.match(line) if isinstance(line, str) else None
        if not match:
            continue
        a, ac, arrow, b, bc, inactive = match.groups()
        ends = (change(a.strip(), ac), change(b.strip(), bc))
        if ends != ((a.strip(), ac), (b.strip(), bc)):
            lines[i] = relationship_line(ends[0], arrow, ends[1], bool(inactive))
            count += 1
    return count


def relationship_line(start: tuple[str, str], arrow: str, end: tuple[str, str], inactive: bool) -> str:
    shape = config.data(*lookup.EDIT_PATH)["relationship"]
    return shape["line"].format(start=start[0], start_column=start[1], arrow=arrow, end=end[0], end_column=end[1]) + (shape["inactive"] if inactive else "")


def name_token(new: str, quoted: bool) -> str:
    return dax.table(new) if quoted or not dax.simple(new) else new
