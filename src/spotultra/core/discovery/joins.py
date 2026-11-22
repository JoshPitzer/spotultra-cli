import re

from .. import dax, library
from . import models, profile

_ID_LIKE = re.compile(r"(id|key|code|number|no)$", re.I)
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_NOISE = {"id", "key", "code", "number", "no", "to", "of", "the", "by"}
_BATCH = 60


def _words(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text)} - _NOISE


def _affinity(column: str, key_table: str, key_column: str) -> int:
    words = _words(column)
    return (4 if column == key_column else 0) + 2 * len(words & _words(key_table)) + len(words & _words(key_column))


def candidates(profiles: list[dict]) -> list[tuple]:
    keys = [(t, c) for t in profiles for c in t["columns"] if t["rows"] and c.get("distinct") == t["rows"] and not c.get("blank")]
    pairs = []
    for t in profiles:
        for c in t["columns"]:
            if not _ID_LIKE.search(c["name"]) or (c.get("distinct") or 0) < 2:
                continue
            is_key = c.get("distinct") == t["rows"] and not c.get("blank")
            scored = [
                (_affinity(c["name"], kt["name"], kc["name"]), kt, kc)
                for kt, kc in keys
                if not (kt is t and kc is c) and c.get("distinct", 0) <= kt["rows"] and not (is_key and c["name"] != kc["name"])
            ]
            pairs += [(t, c, kt, kc, score) for score, kt, kc in scored if score]
    return pairs


def queries(pairs: list[tuple]) -> list[str]:
    v = f"'{models.VALUES}'"
    item, column, value = (f"{v}[{models.COLUMNS[k]}]" for k in ("item", "column", "value"))
    keys, aliases = library.exchange_names()["profile_record"], library.spec_keys()["discovery"]["aliases"]
    position = keys["position"]
    index, orphans = dax.string(aliases["index"]), dax.string(aliases["orphans"])

    def values(table: dict, name: str) -> str:
        return f'CALCULATETABLE(VALUES({value}), {item} = {int(table[position])}, {column} = {dax.string(name)}, {value} <> "", {profile.readable(v)})'

    name = keys["name"]
    rows = [f"ROW({index}, {i}, {orphans}, COUNTROWS(EXCEPT({values(t, c[name])}, {values(kt, kc[name])})))" for i, (t, c, kt, kc, _) in enumerate(pairs)]
    return [dax.evaluate_union(rows[i : i + _BATCH]) for i in range(0, len(rows), _BATCH)]


def confirmed(pairs: list[tuple], results: list[dict]) -> list[dict]:
    contained = [pairs[r["i"]] for r in results if not r["orphans"]]
    best: dict[tuple[str, str], int] = {}
    for t, c, _, _, score in contained:
        best[(t["name"], c["name"])] = max(score, best.get((t["name"], c["name"]), 0))
    return [
        {"from": f"{t['name']}[{c['name']}]", "to": f"{kt['name']}[{kc['name']}]"} for t, c, kt, kc, score in contained if score == best[(t["name"], c["name"])]
    ]
