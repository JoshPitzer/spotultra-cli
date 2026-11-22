import re

PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_ESCAPED = {"\u007f", "\u0085", " ", " "}


def escape(value) -> str:
    text = str(value)
    out = []
    for i, ch in enumerate(text):
        if ch == '"':
            out.append('""')
        elif ch == "#" and text[i + 1 : i + 2] == "(":
            out.append("#(#)")
        elif ord(ch) < 32 or ch in _ESCAPED:
            out.append(f"#({ord(ch):04X})")
        else:
            out.append(ch)
    return "".join(out)


def text(value) -> str:
    return '"' + escape(value) + '"'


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
    while j < len(m):
        if m[j] == '"':
            if m[j + 1 : j + 2] == '"':
                j += 2
                continue
            return j + 1
        j += 1
    return len(m)
