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


def misplaced_placeholders(m: str) -> list[tuple[str, int, int, str]]:
    found, i = [], 0
    while i < len(m):
        if m.startswith("//", i):
            j = m.find("\n", i)
            i = len(m) if j < 0 else j
        elif m.startswith("/*", i):
            j = m.find("*/", i + 2)
            i = len(m) if j < 0 else j + 2
        elif m.startswith('#"', i) or m[i] == '"':
            start = i + (2 if m[i] == "#" else 1)
            end = _closing(m, start)
            if m[i] == "#":
                found += [(p.group(1), *_position(m, start + p.start()), 'inside #"..."') for p in PLACEHOLDER.finditer(m, start, end)]
            i = end
        else:
            p = PLACEHOLDER.match(m, i)
            if p:
                found.append((p.group(1), *_position(m, i), "outside a text literal"))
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


def _position(m: str, i: int) -> tuple[int, int]:
    line = m.count("\n", 0, i) + 1
    return line, i - (m.rfind("\n", 0, i) + 1) + 1
