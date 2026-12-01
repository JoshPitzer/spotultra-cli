from dataclasses import dataclass

from ... import config, datafiles
from .. import library
from . import joins


@dataclass(frozen=True)
class Mapping:
    expression: str
    source: str
    child: tuple[str, str]
    parent: tuple[str, str]


@dataclass
class Check:
    mapping: Mapping
    pair: tuple | None = None
    status: str = "unverified"
    detail: str = ""


def _texts():
    return config.data(*datafiles.MESSAGES_CORE_DISCOVERY)["documented"]


def _identity(endpoint):
    return tuple(name.casefold() for name in endpoint)


def _named(records, name):
    matches = [r for r in records if r["name"].casefold() == name.casefold()]
    return matches[0] if len(matches) == 1 else None


def resolve(tables, mappings, *, planning=False):
    if not mappings:
        return []
    texts = _texts()
    untyped = config.data(*datafiles.DISCOVERY_PROFILE)["joins"]["untyped"]
    checks = []
    for mapping in mappings:
        check = Check(mapping, detail=texts["unchecked"])
        checks.append(check)
        tables_pair = [_named(tables, endpoint[0]) for endpoint in (mapping.child, mapping.parent)]
        child, parent = tables_pair
        if child is None or parent is None:
            check.detail = texts["table"].format(name=mapping.child[0] if child is None else mapping.parent[0])
            continue
        fk, pk = (_named(t["columns"], e[1]) for t, e in zip(tables_pair, (mapping.child, mapping.parent), strict=True))
        if fk is None or pk is None:
            table, column = mapping.child if fk is None else mapping.parent
            check.detail = texts["column"].format(table=table, column=column)
            continue
        if child is parent and fk is pk:
            check.status, check.detail = "failed", texts["self"]
            continue
        if any(not c.get("type") or c["type"] in untyped for c in (fk, pk)):
            check.detail = texts["untyped"]
            continue
        if not joins.compatible(fk["type"], pk["type"]):
            check.status, check.detail = "failed", texts["types"].format(child=fk["type"], parent=pk["type"])
            continue
        if not planning:
            if pk.get("blank"):
                check.status, check.detail = "failed", texts["blank"]
                continue
            if not fk.get("distinct"):
                check.detail = texts["empty_child"]
                continue
        check.pair = (child, fk, parent, pk, 0)
    return checks


def unspecified(pairs, mappings):
    if not mappings:
        return pairs
    children = {_identity(m.child) for m in mappings}
    return [pair for pair in pairs if _identity((pair[0]["name"], pair[1]["name"])) not in children]


def query_checks(tables, mappings):
    checks = resolve(tables, mappings)
    for check in checks:
        if check.pair:
            _, _, parent, pk, _ = check.pair
            if "sampled" not in parent and pk.get("distinct") != parent["rows"]:
                check.status, check.detail, check.pair = "failed", _texts()["duplicate"], None
    return checks


def unique_pairs(checks):
    pairs = {}
    for check in checks:
        if check.pair:
            pairs.setdefault((_identity(check.mapping.child), _identity(check.mapping.parent)), check.pair)
    return list(pairs.values())


def query_result(check, rows, error):
    texts = _texts()
    if error is not None:
        check.detail = str(error)
        return
    aliases = config.data(*datafiles.LANGUAGES_DAX)["discovery"]["aliases"]
    if len(rows) != 1 or rows[0].get(aliases["index"]) != 0:
        return
    row = rows[0]
    if row.get(aliases["parent_key_verified"]) is False:
        check.detail = texts["parent"]
        if row.get("parent_blanks"):
            check.status, check.detail = "failed", texts["blank"]
        elif row.get("parent_rows", 0) > row.get("parent_distinct", row.get("parent_rows", 0)):
            check.status, check.detail = "failed", texts["duplicate"]
        return
    if row.get(aliases["parent_key_verified"]) is not True:
        return
    missing = row.get(aliases["orphans"])
    if type(missing) is not int or missing < 0:
        return
    check.status = "failed" if missing else "verified"
    check.detail = texts["orphans"].format(count=missing) if missing else texts["verified"]


def child_of_link(link):
    keys = library.exchange_names()["profile_record"]
    return link.get(keys["endpoints"], {}).get(keys["from"]) or _display_endpoint(link[keys["from"]])


def publish(summary, checks):
    if not checks:
        return summary
    keys = library.exchange_names()["profile_record"]
    children = {_identity(check.mapping.child) for check in checks}
    existing = summary[keys["joins"]]

    kept = [link for link in existing if _identity(child_of_link(link)) not in children]
    records = []
    lines = []
    for check in checks:
        mapping = check.mapping
        if check.status == "verified":
            child, fk, parent, pk, _ = check.pair
            link = library.profile_link((child["name"], fk["name"]), (parent["name"], pk["name"]))
            if link not in kept:
                kept.append(link)
        record = {"relationship": mapping.expression, "source": mapping.source, "status": check.status, "detail": check.detail}
        records.append(record)
        lines.append(_texts()["note"].format(**record))
    return {**summary, keys["joins"]: kept, "documented_relationships": records, keys["notes"]: [*summary[keys["notes"]], *lines]}


def _display_endpoint(text):
    table, _, column = text.partition("[")
    return table, column[:-1]
