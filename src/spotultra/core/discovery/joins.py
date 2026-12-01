import re
from collections import defaultdict

from ... import config, datafiles
from .. import dax, library
from . import models, profile


def _rules() -> dict:
    return config.data(*datafiles.DISCOVERY_PROFILE)["joins"]


def _words(text: str) -> set[str]:
    rules = _rules()
    return {w.lower() for w in re.findall(rules["word"], text)} - set(rules["noise"])


def _table_words(name: str) -> set[str]:
    words = _words(name)
    suffix = _rules()["table_plural_suffix"]
    return words | {word.removesuffix(suffix) for word in words if len(word) > len(suffix) and word.endswith(suffix)}


def _parent_index(profiles: list[dict], record: dict, rules: dict, probe_sampled: bool, known_keys: set | frozenset):
    parents, by_name, by_word = [], defaultdict(list), defaultdict(list)
    for table in profiles:
        rows = table[record["rows"]]
        sampled = record["sampled"] in table
        if not rows and not sampled:
            continue
        population = table.get(record["sampled"]) if sampled else rows
        table_words = _table_words(table[record["name"]])
        for column in table[record["columns"]]:
            name = column[record["name"]]
            verified = (table[record["name"]], name) in known_keys
            if column.get(record["blank"]) or (sampled and not (probe_sampled or verified)):
                continue
            if not verified and (not population or column.get("distinct_exact") is False or column.get(record["distinct"]) != population):
                continue
            index = len(parents)
            parents.append((table, column))
            by_name[name.casefold()].append(index)
            column_words = _words(name)
            for word in table_words | column_words:
                weight = (rules["table_word"] if word in table_words else 0) + (word in column_words)
                by_word[word].append((index, weight))
    return parents, by_name, by_word


def compatible(left: str | None, right: str | None) -> bool:
    rules = _rules()
    if not left or not right or left in rules["untyped"] or right in rules["untyped"]:
        return True
    return any(left in group and right in group for group in rules["type_groups"])


def candidates(profiles: list[dict], *, database: bool = False, probe_sampled: bool = False, known_keys: set | frozenset = frozenset()) -> list[tuple]:
    record, rules = library.exchange_names()["profile_record"], _rules()
    columns, rows, distinct, blank, name, kind = (record[k] for k in ("columns", "rows", "distinct", "blank", "name", "type"))
    parents, by_name, by_word = _parent_index(profiles, record, rules, probe_sampled, known_keys)
    shared = set.intersection(*(_table_words(t[name]) for t in profiles)) if database and len(profiles) > 1 else set()
    pairs = []
    for t in profiles:
        for c in t[columns]:
            child_distinct = c.get(distinct)
            if child_distinct == 0 or (child_distinct is None and not database):
                continue
            exact_name = c[name].casefold()
            scores = {i: rules["same_name"] for i in by_name.get(exact_name, ())}
            for word in _words(c[name]) - shared:
                for i, weight in by_word.get(word, ()):
                    scores[i] = scores.get(i, 0) + weight
            is_key = c.get("distinct_exact") is not False and child_distinct == t[rows] and not c.get(blank)
            for i in sorted(scores):
                kt, kc = parents[i]
                if (kt is t and kc is c) or (c.get("distinct_exact") is not False and record["sampled"] not in kt and (child_distinct or 0) > kt[rows]):
                    continue
                if is_key and exact_name != kc[name].casefold():
                    continue
                if compatible(c.get(kind), kc.get(kind)):
                    pairs.append((t, c, kt, kc, scores[i]))
    return pairs


def queries(pairs: list[tuple], *, parent_evidence: bool = False) -> list[str]:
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
    rows = []
    for i, (t, c, kt, kc, _) in enumerate(pairs):
        child = values(t, c[name])
        if keys["sampled"] in kt:
            full = forms["table"].format(table=models.PARENT_KEYS)
            item_ref, column_ref, key_ref = (member.format(table=full, column=models.COLUMNS[k]) for k in ("item", "column", "value"))
            rows.append(
                forms["verified_parent"].format(
                    table=full,
                    item=item_ref,
                    position=int(kt[position]),
                    column=column_ref,
                    name=dax.string(kc[name]),
                    key=key_ref,
                    values=child,
                    index=index,
                    i=i,
                    orphans=orphans,
                    proof=dax.string(aliases["parent_key_verified"]),
                    evidence=forms["parent_evidence"].format(key=key_ref) if parent_evidence else "",
                )
            )
        else:
            rows.append(
                forms["orphans"].format(
                    index=index, i=i, orphans=orphans, values=child, keys=values(kt, kc[name]), proof=dax.string(aliases["parent_key_verified"])
                )
            )
    return [dax.evaluate_union(rows[i : i + batch]) for i in range(0, len(rows), batch)]


def confirmed(pairs: list[tuple], results: list[dict], notes: list[str] | None = None) -> list[dict]:
    aliases = config.data(*datafiles.LANGUAGES_DAX)["discovery"]["aliases"]
    sampled = library.exchange_names()["profile_record"]["sampled"]
    contained = [
        r[aliases["index"]]
        for r in results
        if r.get(aliases["orphans"]) == 0 and (sampled not in pairs[r[aliases["index"]]][2] or r.get(aliases["parent_key_verified"]) is True)
    ]
    if notes is not None:
        rejected = {r[aliases["index"]] for r in results if sampled in pairs[r[aliases["index"]]][2] and r.get(aliases["parent_key_verified"]) is not True}
        keys = library.exchange_names()["profile_record"]
        text = config.data(*datafiles.MESSAGES_CORE_DISCOVERY)["profile"]["parent_unverified"]
        targets = dict.fromkeys((pairs[i][2][keys["name"]], pairs[i][3][keys["name"]]) for i in sorted(rejected))
        notes.extend(text.format(table=table, column=column) for table, column in targets)
    drafted, refused = chosen(pairs, contained)
    if notes is not None and refused:
        keys = library.exchange_names()["profile_record"]
        text = config.data(*datafiles.MESSAGES_CORE_DISCOVERY)["profile"]["join_tied"]
        targets = defaultdict(list)
        for i in sorted(refused):
            _, _, kt, kc, _ = pairs[i]
            child = _child(pairs[i])
            link = library.profile_link(child, (kt[keys["name"]], kc[keys["name"]]))
            targets[link[keys["from"]]].append(link[keys["to"]])
        notes.extend(text.format(source=child, targets=config.listed(parents)) for child, parents in targets.items())
    return drafted


def links(pairs: list[tuple]) -> list[dict]:
    name = library.exchange_names()["profile_record"]["name"]
    return [library.profile_link((t[name], c[name]), (kt[name], kc[name])) for t, c, kt, kc, _ in pairs]


def link_key(link: dict, keys: dict) -> tuple:
    ends = link.get(keys["endpoints"]) or {}
    return tuple(tuple(ends[side]) if side in ends else link[side] for side in (keys["from"], keys["to"]))


def floor() -> float:
    return _rules()["min_coverage"]


def _best(pairs: list[tuple], held: list[int], coverage: dict[int, float] | None) -> list[int]:
    top = max(pairs[i][4] for i in held)
    best = [i for i in held if pairs[i][4] == top]
    if coverage is None:
        return best
    high = max(coverage[i] for i in best)
    return [i for i in best if coverage[i] == high]


def chosen(pairs: list[tuple], contained: list[int], coverage: dict[int, float] | None = None) -> tuple[list[dict], dict[int, str]]:
    rules, keys = _rules(), library.exchange_names()["profile_record"]
    reasons, found, least = rules["reasons"], links(pairs), floor()
    groups: dict[tuple[str, str], list[int]] = {}
    for i in contained:
        groups.setdefault((pairs[i][0][keys["name"]], pairs[i][1][keys["name"]]), []).append(i)
    drafted, refused = {}, {}
    for held in groups.values():
        firm = [i for i in held if coverage is None or (coverage.get(i) or 0) >= least]
        thin = [i for i in held if i not in firm]
        if firm:
            best = _best(pairs, firm, coverage)
            refused.update(dict.fromkeys(thin, reasons["covered_better"]))
        else:
            best = _best(pairs, thin, None)
            refused.update(dict.fromkeys([i for i in thin if i not in best], reasons["named_better"]))
        if len(best) > 1:
            refused.update(dict.fromkeys(best, reasons["tied"]))
        else:
            drafted[best[0]] = found[best[0]] if firm else {**found[best[0]], keys["sparse"]: coverage[best[0]]}
    return [drafted[i] for i in sorted(drafted)], refused


def measured(summary: dict, checked: list, pairs: list[tuple], texts: dict) -> dict:
    keys = library.exchange_names()["profile_record"]
    found = {link_key(link, keys): held for link, *held in checked}
    measured = [found.get(link_key(link, keys)) for link in links(pairs)]
    contained = [i for i, held in enumerate(measured) if held and held[0]]
    drafted, refused = chosen(pairs, contained, {i: measured[i][3] for i in contained})
    ends = {link_key(link, keys): keys["sparse"] in link for link in drafted}
    lines = [line for pair, (whole, line, matched, _) in found.items() if ends.get(pair) is False or (not whole and matched)]
    for pair, sparse in ends.items():
        if sparse:
            _, line, _, coverage = found[pair]
            lines.append(texts["join_coverage_unknown" if coverage is None else "join_sparse"].format(line=line, floor=floor()))
    lines += [texts["join_refused"][reason].format(line=measured[i][1], floor=floor()) for i, reason in refused.items()]
    return {**summary, keys["joins"]: drafted, keys["notes"]: summary[keys["notes"]] + lines}


def _child(pair: tuple) -> tuple[str, str]:
    name = library.exchange_names()["profile_record"]["name"]
    return pair[0][name], pair[1][name]


def _undeclared(declared: list, pairs: list[tuple]) -> list[tuple]:
    children = {(child, fk) for child, fk, _, _, _ in declared}
    return [pair for pair in pairs if _child(pair) not in children]


def _declared_pairs(summary: dict, declared: list) -> list[tuple]:
    keys = library.exchange_names()["profile_record"]
    tables = {t[keys["name"]]: t for t in summary[keys["tables"]]}

    def column(table: str, name: str) -> tuple[dict, dict] | None:
        t = tables.get(table)
        c = next((c for c in t[keys["columns"]] if c[keys["name"]] == name), None) if t else None
        return (t, c) if c else None

    ends = [(column(child, fk), column(parent, pk)) for child, fk, parent, pk, single in declared if single]
    return [(*child, *parent, 0) for child, parent in ends if child and parent]


def _with_declared_keys(summary: dict, declared: set) -> list[dict]:
    record = library.exchange_names()["profile_record"]
    return [
        {
            **t,
            record["columns"]: [
                {**c, record["distinct"]: t[record["rows"]] if (t[record["name"]], c[record["name"]]) in declared else None} for c in t[record["columns"]]
            ],
        }
        for t in summary[record["tables"]]
    ]


def planned_pairs(summary: dict, declared: list, keys: set, cap: int, specified: set | frozenset = frozenset()) -> tuple[list[tuple], int]:
    tables = _with_declared_keys(summary, keys)
    p = library.exchange_names()["profile_record"]
    provisional = {(t[p["name"]], c[p["name"]]) for t in tables if p["sampled"] in t for c in t[p["columns"]]}
    pairs = _undeclared(declared, candidates(tables, database=True, known_keys=provisional))
    if specified:
        pairs = [pair for pair in pairs if tuple(v.casefold() for v in _child(pair)) not in specified]
    return pairs[:cap], max(len(pairs) - cap, 0)


def source_related(summary: dict, declared: list, checked: list, enforced: list, unchecked: list, left: int, cap: int, texts: dict, proven: set) -> dict:
    keys = library.exchange_names()["profile_record"]
    sampled = {t[keys["name"]] for t in summary[keys["tables"]] if keys["sampled"] in t}
    eligible = [d for d in declared if d[2] not in sampled or (d[2], d[3]) in proven]
    pairs = _undeclared(declared, candidates(summary[keys["tables"]], database=True, known_keys=proven)) + _declared_pairs(summary, eligible)
    found = measured(summary, checked, pairs, texts)
    held = {link_key(link, keys) for link in links(pairs)}
    ruled = [texts["join_ruled_out"].format(line=line) for link, whole, line, *_ in checked if whole and link_key(link, keys) not in held]
    capped = [texts["check_capped"].format(count=left, cap=cap)] if left else []
    lines = [line for _, line in enforced] + ruled + unchecked + capped
    return {
        **found,
        keys["joins"]: [link for link, _ in enforced if link and link_key(link, keys) in held] + found[keys["joins"]],
        keys["notes"]: found[keys["notes"]] + lines,
    }
