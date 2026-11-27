import re

from ... import config, datafiles
from .. import dax, library
from . import models, profile


def _rules() -> dict:
    return config.data(*datafiles.DISCOVERY_PROFILE)["joins"]


def _words(text: str) -> set[str]:
    rules = _rules()
    return {w.lower() for w in re.findall(rules["word"], text)} - set(rules["noise"])


def _affinity(column: str, key_table: str, key_column: str) -> int:
    rules = _rules()
    words = _words(column)
    return (rules["same_name"] if column == key_column else 0) + rules["table_word"] * len(words & _words(key_table)) + len(words & _words(key_column))


def _joinable(left: str | None, right: str | None) -> bool:
    rules = _rules()
    if not left or not right or left in rules["untyped"] or right in rules["untyped"]:
        return True
    return any(left in group and right in group for group in rules["type_groups"])


def candidates(profiles: list[dict]) -> list[tuple]:
    record, rules = library.exchange_names()["profile_record"], _rules()
    columns, rows, distinct, blank, name, kind = (record[k] for k in ("columns", "rows", "distinct", "blank", "name", "type"))
    whole = [t for t in profiles if t[rows] and not t.get(record["sampled"])]
    keys = [(t, c) for t in whole for c in t[columns] if c.get(distinct) == t[rows] and not c.get(blank)]
    pairs = []
    for t in profiles:
        for c in t[columns]:
            if not re.search(rules["id_like"], c[name], re.I) or (c.get(distinct) or 0) < rules["min_distinct"]:
                continue
            is_key = c.get(distinct) == t[rows] and not c.get(blank)
            scored = [
                (_affinity(c[name], kt[name], kc[name]), kt, kc)
                for kt, kc in keys
                if not (kt is t and kc is c)
                and c.get(distinct, 0) <= kt[rows]
                and not (is_key and c[name] != kc[name])
                and _joinable(c.get(kind), kc.get(kind))
            ]
            pairs += [(t, c, kt, kc, score) for score, kt, kc in scored if score]
    return pairs


def queries(pairs: list[tuple]) -> list[str]:
    forms = config.data(*datafiles.LANGUAGES_DAX)["discovery"]
    v, member = forms["table"].format(table=models.VALUES), config.data(*datafiles.LANGUAGES_DAX)["references"]["member"]
    item, column, value = (member.format(table=v, column=models.COLUMNS[k]) for k in ("item", "column", "value"))
    keys, aliases = library.exchange_names()["profile_record"], forms["aliases"]
    position = keys["position"]
    index, orphans = dax.string(aliases["index"]), dax.string(aliases["orphans"])

    def values(table: dict, name: str) -> str:
        return forms["join_values"].format(
            value=value, item=item, position=int(table[position]), column=column, name=dax.string(name), readable=profile.readable(v)
        )

    name, batch = keys["name"], _rules()["batch"]
    rows = [
        forms["orphans"].format(index=index, i=i, orphans=orphans, values=values(t, c[name]), keys=values(kt, kc[name]))
        for i, (t, c, kt, kc, _) in enumerate(pairs)
    ]
    return [dax.evaluate_union(rows[i : i + batch]) for i in range(0, len(rows), batch)]


def confirmed(pairs: list[tuple], results: list[dict]) -> list[dict]:
    aliases = config.data(*datafiles.LANGUAGES_DAX)["discovery"]["aliases"]
    return chosen(pairs, [r[aliases["index"]] for r in results if not r[aliases["orphans"]]])[0]


def links(pairs: list[tuple]) -> list[dict]:
    keys, member = library.exchange_names()["profile_record"], config.data(*datafiles.LANGUAGES_DAX)["references"]["member"]
    name = keys["name"]
    return [
        {keys["from"]: member.format(table=t[name], column=c[name]), keys["to"]: member.format(table=kt[name], column=kc[name])} for t, c, kt, kc, _ in pairs
    ]


def floor() -> float:
    return _rules()["min_coverage"]


def chosen(pairs: list[tuple], contained: list[int], coverage: dict[int, float] | None = None) -> tuple[list[dict], dict[int, str]]:
    name, found, least = library.exchange_names()["profile_record"]["name"], links(pairs), floor()
    refused = {i: "thin" for i in contained if coverage is not None and (coverage.get(i) or 0) < least}
    groups: dict[tuple[str, str], list[int]] = {}
    for i in contained:
        if i not in refused:
            groups.setdefault((pairs[i][0][name], pairs[i][1][name]), []).append(i)
    drafted = []
    for held in groups.values():
        top = max(pairs[i][4] for i in held)
        best = [i for i in held if pairs[i][4] == top]
        if coverage is not None:
            high = max(coverage[i] for i in best)
            best = [i for i in best if coverage[i] == high]
        if len(best) > 1:
            refused.update(dict.fromkeys(best, "tied"))
        else:
            drafted += best
    return [found[i] for i in sorted(drafted)], refused
