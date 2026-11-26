import re
from functools import cache

from .. import config, datafiles
from ..errors import SpecError

KEYWORDS = set(config.data(*datafiles.LANGUAGES_DAX)["syntax"]["keywords"])
SEPARATOR = config.data(*datafiles.LANGUAGES_DAX)["joined"]["separator"]
LONG = config.data(*datafiles.LANGUAGES_DAX)["joined"]["long"]


def table(name: str) -> str:
    syntax = _syntax()
    return syntax["quoted"] + name.replace(syntax["quoted"], syntax["quoted_escaped"]) + syntax["quoted"]


def column(table_name: str, column_name: str) -> str:
    references = config.data(*datafiles.LANGUAGES_DAX)["references"]
    escaped = column_name.replace(references["close"], references["close_escaped"])
    return references["member"].format(table=table(table_name), column=escaped)


def simple(name: str) -> bool:
    return bool(_simple().fullmatch(name))


def pieces(expr: str, tables: list[str]):
    spaced = sorted((t for t in tables if not _simple().fullmatch(t)), key=len, reverse=True)
    i = 0
    while i < len(expr):
        name = next((t for t in spaced if _spaced_at(expr, i, t)), None) if _starts_word(expr, i) else None
        kind, text = ("spaced", expr[i : i + len(name)]) if name else token_at(expr, i)
        yield kind, text
        i += len(text)


def tokens(expr: str):
    i = 0
    while i < len(expr):
        kind, text = token_at(expr, i)
        yield kind, i, text
        i += len(text)


def token_at(expr: str, i: int) -> tuple[str, str]:
    lexer = _lexer()
    ch = expr[i]
    if ch in lexer["delimited"]:
        kind, close = lexer["delimited"][ch]
        j = _closing(expr, i + 1, close)
        if j is None:
            raise SpecError(config.data(*datafiles.MESSAGES_CORE_CORE)["dax"]["unterminated"].format(delimiter=ch, position=i + 1, snippet=expr[i:]))
        return kind, expr[i:j]
    if expr.startswith(lexer["line_comments"], i):
        j = expr.find(lexer["line_end"], i)
        return "comment", expr[i : len(expr) if j < 0 else j]
    opening, closing = lexer["block_comment"]
    if expr.startswith(opening, i):
        j = expr.find(closing, i + len(opening))
        return "comment", expr[i : len(expr) if j < 0 else j + len(closing)]
    match = lexer["word"].match(expr, i)
    if match:
        return "word", match.group(0)
    return "other", ch


def _closing(expr: str, j: int, close: str) -> int | None:
    while j < len(expr):
        if expr[j] == close:
            if expr[j + 1 : j + 2] == close:
                j += 2
                continue
            return j + 1
        j += 1
    return None


def _next_code(expr: str, j: int) -> str:
    comments = _lexer()["comments"]
    while j < len(expr):
        if expr[j].isspace():
            j += 1
        elif expr.startswith(comments, j):
            j += len(token_at(expr, j)[1])
        else:
            return expr[j]
    return ""


def variables(expr: str) -> set[str]:
    code = " ".join(text for kind, _, text in tokens(expr) if kind in ("word", "other"))
    return {v.lower() for v in _variable().findall(code)}


def quote_tables(expr: str, tables: list[str]) -> str:
    syntax, pattern = _syntax(), _simple()
    simple = {t.lower() for t in tables if pattern.fullmatch(t)}
    spaced = sorted((t for t in tables if not pattern.fullmatch(t)), key=len, reverse=True)
    declared = variables(_without_spaced(expr, spaced))
    out, i = [], 0
    while i < len(expr):
        name = next((t for t in spaced if _spaced_at(expr, i, t)), None) if _starts_word(expr, i) else None
        if name:
            out.append(table(expr[i : i + len(name)]))
            i += len(name)
            continue
        kind, text = token_at(expr, i)
        following = _next_code(expr, i + len(text)) if kind == "word" else ""
        lowered = text.lower()
        is_table = kind == "word" and lowered in simple and lowered not in declared and following in syntax["table_followers"]
        if is_table and (following == syntax["bracket"] or lowered not in KEYWORDS):
            text = table(text)
        out.append(text)
        i += len(token_at(expr, i)[1])
    return "".join(out)


def _starts_word(expr: str, i: int) -> bool:
    lexer = _lexer()
    return (expr[i].isalpha() or expr[i] == lexer["word_start"]) and (i == 0 or not (expr[i - 1].isalnum() or expr[i - 1] in lexer["word_before"]))


def _without_spaced(expr: str, spaced: list[str]) -> str:
    quote = _syntax()["quoted"]
    for name in spaced:
        expr = re.sub(re.escape(name), lambda m: table(m.group(0)), expr, flags=re.I) if quote in name else expr
    return expr


def _spaced_at(expr: str, start: int, name: str) -> bool:
    end = start + len(name)
    return expr[start:end].lower() == name.lower() and not (end < len(expr) and (expr[end].isalnum() or expr[end] == _lexer()["word_start"]))


def skip_comments(expr: str) -> str:
    i = 0
    while i < len(expr):
        kind, text = token_at(expr, i)
        if kind != "comment" and not text.isspace():
            return expr[i:]
        i += len(text)
    return ""


def references(expr: str, tables: list[str]) -> dict:
    syntax, closing = _syntax(), config.data(*datafiles.LANGUAGES_DAX)["references"]
    found = {"qualified": [], "bare": [], "strings": set(), "constructed": False, "unwrapped": []}
    spaced = sorted((t for t in tables if not _simple().fullmatch(t)), key=len, reverse=True)
    pending, i, calls, called = None, 0, [], False
    while i < len(expr):
        name = next((t for t in spaced if _spaced_at(expr, i, t)), None) if _starts_word(expr, i) else None
        if name:
            pending = expr[i : i + len(name)] if _next_code(expr, i + len(name)) == syntax["bracket"] else None
            i, called = i + len(name), False
            continue
        kind, text = token_at(expr, i)
        i += len(text)
        if kind == "comment" or (kind == "other" and text.isspace()):
            continue
        if kind == "string":
            found["strings"].add(text[1:-1].replace(syntax["string_escaped"], syntax["string"]))
        if kind == "other" and text == closing["constructor_open"]:
            found["constructed"] = True
        if kind == "other" and text == closing["call_open"]:
            calls.append(called)
        elif kind == "other" and text == closing["call_close"] and calls:
            calls.pop()
        called = kind == "word"
        if kind == "bracket":
            column = text[1:-1].replace(closing["close_escaped"], closing["close"])
            (found["qualified"].append((pending, column)) if pending is not None else found["bare"].append(column))
            if pending is not None and not any(calls):
                found["unwrapped"].append((pending, column))
            pending = None
            continue
        if kind in ("word", "quoted") and _next_code(expr, i) == syntax["bracket"]:
            pending = text[1:-1].replace(syntax["quoted_escaped"], syntax["quoted"]) if kind == "quoted" else text
            continue
        pending = None
    return found


def constructed_column(name: str) -> bool:
    return bool(re.fullmatch(config.data(*datafiles.LANGUAGES_DAX)["references"]["constructed_column"], name, re.IGNORECASE))


def string(value: str) -> str:
    syntax = _syntax()
    return syntax["string"] + str(value).replace(syntax["string"], syntax["string_escaped"]) + syntax["string"]


def _text(value: str) -> str:
    return _joined()["unichar"].format(code=ord(value)) if len(value) == 1 and ord(value) < 32 else string(value)


def escaped(expr: str, limit: int | None = None) -> str:
    forms = _joined()
    chain = expr
    for raw, code in forms["escapes"]:
        chain = forms["substitute"].format(text=chain, old=_text(raw), new=string(chr(92) + code))
    return chain if limit is None else forms["limited"].format(text=expr, limit=limit, long=string(LONG), chain=chain)


def separator() -> str:
    return _text(SEPARATOR)


def joined(table_expr: str, item: str, order: str) -> str:
    return _joined()["concatenate"].format(table=table_expr, item=item, separator=separator(), order=order)


def unescape(text: str) -> str:
    unescaped = {code: raw for raw, code in _joined()["escapes"]}
    return re.compile(_joined()["escaped"], re.S).sub(lambda m: unescaped.get(m.group(1), m.group(0)), text)


def split_joined(text: str | None) -> tuple[list[str], int]:
    parts = str(text).split(SEPARATOR) if text else []
    return [unescape(p) for p in parts if p != LONG], sum(p == LONG for p in parts)


def evaluate_union(rows: list[str]) -> str:
    forms = config.data(*datafiles.LANGUAGES_DAX)["union"]
    return forms["evaluate"].format(rows=rows[0] if len(rows) == 1 else forms["union"].format(rows=forms["separator"].join(rows)))


def reserved_variables(expr: str) -> list[str]:
    names = config.data(*datafiles.LANGUAGES_DAX)["reserved"]
    reserved = frozenset(names["functions"]) | frozenset(names["keywords"])
    code = " ".join(text for kind, _, text in tokens(expr) if kind in ("word", "other"))
    seen: dict[str, str] = {}
    for name in _variable().findall(code):
        if name.lower() in reserved and name.lower() not in seen:
            seen[name.lower()] = name
    return list(seen.values())


@cache
def _lexer() -> dict:
    syntax = _syntax()
    close = config.data(*datafiles.LANGUAGES_DAX)["references"]["close"]
    return {
        "delimited": {syntax["string"]: ("string", syntax["string"]), syntax["quoted"]: ("quoted", syntax["quoted"]), syntax["bracket"]: ("bracket", close)},
        "line_comments": tuple(syntax["line_comments"]),
        "line_end": syntax["line_end"],
        "block_comment": tuple(syntax["block_comment"]),
        "comments": (*syntax["line_comments"], syntax["block_comment"][0]),
        "word": re.compile(syntax["word"]),
        "word_start": syntax["word_start"],
        "word_before": syntax["word_before"],
    }


def _simple() -> re.Pattern:
    return re.compile(_syntax()["simple"])


def _variable() -> re.Pattern:
    return re.compile(_syntax()["variable"], re.I)


def _syntax() -> dict:
    return config.data(*datafiles.LANGUAGES_DAX)["syntax"]


def _joined() -> dict:
    return config.data(*datafiles.LANGUAGES_DAX)["joined"]
