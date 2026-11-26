import re

from .. import config, datafiles

PLACEHOLDER = re.compile(config.data(*datafiles.LANGUAGES_M)["template"]["placeholder"])


def _language() -> dict:
    return config.data(*datafiles.LANGUAGES_M)


def escape(value) -> str:
    lexical, escapes = _language()["lexical"], _language()["escapes"]
    quote, start, characters = lexical["quote"], escapes["start"], set(escapes["characters"])
    text = str(value)
    out = []
    for i, ch in enumerate(text):
        if ch == quote:
            out.append(lexical["escaped_quote"])
        elif text.startswith(start, i):
            out.append(escapes["start_escaped"])
        elif ord(ch) < 32 or ch in characters:
            out.append(escapes["character"].format(code=ord(ch)))
        else:
            out.append(ch)
    return "".join(out)


def text(value) -> str:
    quote = _language()["lexical"]["quote"]
    return quote + escape(value) + quote


def bare_placeholders(m: str, syntax: dict) -> set[int]:
    comments, quotes = syntax["comments"], syntax["quotes"]
    found, i = set(), 0
    while i < len(m):
        comment = next((c for c in comments if m.startswith(c, i)), None)
        quote = next((q for q in quotes if m.startswith(q, i)), None)
        if comment is not None:
            j = m.find(comments[comment], i + len(comment))
            i = len(m) if j < 0 else j + len(comments[comment])
        elif quote is not None:
            i = _closing(m, i + len(quote))
        elif p := PLACEHOLDER.match(m, i):
            found.add(i)
            i = p.end()
        else:
            i += 1
    return found


def _closing(m: str, j: int) -> int:
    quote = _language()["lexical"]["quote"]
    while j < len(m):
        if m[j] == quote:
            if m[j + 1 : j + 2] == quote:
                j += 2
                continue
            return j + 1
        j += 1
    return len(m)


def references(m: str) -> set[str]:
    lexical = config.data(*datafiles.LANGUAGES_M)["lexical"]
    reader = _Reader(tokens(m, lexical), lexical)
    reader.walk(0, len(reader.found), ())
    return reader.free


def qualified(source: str | None, name: str) -> str:
    return name if source is None else config.data(*datafiles.PROJECT_SPEC_KEYS)["source"]["qualified"].format(source=source, name=name)


def renamed(m: str, names: dict[str, str]) -> str:
    lexical = config.data(*datafiles.LANGUAGES_M)["lexical"]
    reader = _Reader(tokens(m, lexical), lexical)
    reader.walk(0, len(reader.found), ())
    out, at = [], 0
    for i in sorted(reader.spots):
        text, _, start, end = reader.found[i]
        if text in names:
            out += [m[at:start], names[text]]
            at = end
    return "".join([*out, m[at:]])


def tokens(m: str, lexical: dict) -> list[tuple[str, bool, int, int]]:
    comments, texts, quoted, quote = lexical["comments"], lexical["texts"], lexical["quoted"], lexical["quote"]
    symbols = sorted(lexical["symbols"], key=len, reverse=True)
    identifier, skipped, keywords = re.compile(lexical["identifier"]), re.compile(lexical["skipped"]), set(lexical["keywords"])
    found, i = [], 0
    while i < len(m):
        comment = next((c for c in comments if m.startswith(c, i)), None)
        text = next((t for t in texts if m.startswith(t, i)), None)
        symbol = next((s for s in symbols if m.startswith(s, i)), None)
        if comment is not None:
            j = m.find(comments[comment], i + len(comment))
            i = len(m) if j < 0 else j + len(comments[comment])
        elif m.startswith(quoted, i):
            j = _closing(m, i + len(quoted))
            found.append((m[i + len(quoted) : j - len(quote)].replace(lexical["escaped_quote"], quote), True, i, j))
            i = j
        elif text is not None:
            i = _closing(m, i + len(text))
        elif match := skipped.match(m, i):
            i = match.end()
        elif match := identifier.match(m, i):
            found.append((match.group(), match.group() not in keywords, i, match.end()))
            i = match.end()
        elif symbol is not None:
            found.append((symbol, False, i, i + len(symbol)))
            i += len(symbol)
        else:
            i += 1
    return found


def _pairs(found: list[tuple[str, bool, int, int]], groups: dict) -> dict[int, int]:
    pairs, open_at = {}, []
    for i, (text, name, _, _) in enumerate(found):
        if not name and text in groups:
            open_at.append(i)
        elif not name and open_at and text == groups[found[open_at[-1]][0]]:
            pairs[open_at.pop()] = i
    return pairs | dict.fromkeys(open_at, len(found))


class _Reader:
    def __init__(self, found: list[tuple[str, bool, int, int]], lexical: dict):
        self.found, self.words = found, lexical
        self.pairs = _pairs(found, lexical["groups"])
        self.free: set[str] = set()
        self.spots: set[int] = set()

    def walk(self, start: int, end: int, scopes: tuple[frozenset, ...]) -> None:
        i = start
        while i < end:
            text, name = self.found[i][:2]
            if name and not any(text in scope for scope in scopes):
                self.free.add(text)
                self.spots.add(i)
            if name:
                i += 1
            elif i in self.pairs:
                i = self._group(i, end, scopes)
            elif self._is(i, "let"):
                i = self._let(i, end, scopes)
            elif text == self.words["each"]["keyword"]:
                stop = self._stop(i + 1, end, True)
                self.walk(i + 1, stop, (*scopes, frozenset({self.words["each"]["defines"]})))
                i = stop
            else:
                i += 1

    def _is(self, i: int, word: str) -> bool:
        return i < len(self.found) and not self.found[i][1] and self.found[i][0] == self.words[word]

    def _group(self, i: int, end: int, scopes: tuple[frozenset, ...]) -> int:
        close = min(self.pairs[i], end)
        arrow = self._arrow(close + 1, end)
        if self.found[i][0] == self.words["parameters"] and arrow is not None:
            stop = self._stop(arrow + 1, end, True)
            self.walk(arrow + 1, stop, (*scopes, self._parameters(i + 1, close)))
            return stop
        if self.found[i][0] == self.words["record"]:
            self._record(i + 1, close, scopes)
        else:
            self.walk(i + 1, close, scopes)
        return close + 1

    def _arrow(self, j: int, end: int) -> int | None:
        while j < end and (self.found[j][1] or self._is(j, "as")):
            j += 1
        return j if j < end and self._is(j, "function") else None

    def _parameters(self, start: int, close: int) -> frozenset:
        names = set()
        for a, b in self._segments(start, close):
            head = next((k for k in range(a, b) if self._is(k, "as")), b)
            given = [self.found[k][0] for k in range(a, head) if self.found[k][1] and self.found[k][0] not in self.words["modifiers"]]
            names.update(given[-1:])
        return frozenset(names)

    def _let(self, i: int, end: int, scopes: tuple[frozenset, ...]) -> int:
        body = self._stop(i + 1, end, False)
        parts = [(self._definition(a, b), b) for a, b in self._segments(i + 1, body)]
        inner = (*scopes, frozenset(name for (name, _), _ in parts if name is not None))
        for (_, begin), b in parts:
            self.walk(begin, b, inner)
        stop = self._stop(min(body + 1, end), end, True)
        self.walk(min(body + 1, end), stop, inner)
        return stop

    def _record(self, start: int, close: int, scopes: tuple[frozenset, ...]) -> None:
        parts = [(self._definition(a, b), b) for a, b in self._segments(start, close)]
        inner = (*scopes, frozenset(name for (name, _), _ in parts if name is not None))
        for (name, begin), b in parts:
            if name is not None:
                self.walk(begin, b, inner)

    def _definition(self, a: int, b: int) -> tuple[str | None, int]:
        k = a
        while k < b and self.found[k][1]:
            k += 1
        if k < b and self._is(k, "define"):
            return self.words["blank"].join(self.found[j][0] for j in range(a, k)), k + 1
        return None, b

    def _segments(self, start: int, end: int) -> list[tuple[int, int]]:
        parts = []
        while True:
            stop = self._stop(start, end, True)
            parts.append((start, stop))
            if stop >= end:
                return parts
            start = stop + 1

    def _stop(self, start: int, end: int, separators: bool) -> int:
        lets, i = 0, start
        while i < end:
            if i in self.pairs:
                i = self.pairs[i] + 1
                continue
            if self._is(i, "let"):
                lets += 1
            elif self._is(i, "in") and lets == 0:
                return i
            elif self._is(i, "in"):
                lets -= 1
            elif separators and lets == 0 and self._is(i, "separator"):
                return i
            i += 1
        return end
