from dataclasses import field, make_dataclass

from .. import config, datafiles

_FIELDS = config.data(*datafiles.EXCHANGE_LAYOUT)["binding_record"]
Match = make_dataclass(
    "Match",
    [
        (_FIELDS["type"], str),
        (_FIELDS["path"], str),
        (_FIELDS["connection_id"], str | None),
        (_FIELDS["connection_name"], str | None),
        (_FIELDS["connectivity"], str | None),
        (_FIELDS["reason"], str, field(default="")),
    ],
    frozen=True,
)


def normalize(path: str, end: str) -> str:
    return str(path).strip().lower().rstrip(end)


def match(
    sources: list[dict],
    connections: list[dict],
    entries: list[dict],
    preferred: str | None = None,
    *,
    members: dict,
    keys: dict,
    reasons: dict,
    signed: dict,
    recorded: tuple[str, ...] = (),
) -> list[Match]:
    listed = {c.get(members["connection_id"]): c for c in connections}
    short = preferred if len(sources) == 1 else None
    results = []
    for source in sources:
        details = _details(source, members)
        kind = details.get(members["details_type"]) or members["datasource_unknown"]
        path = details.get(members["details_path"]) or ""
        target = normalize(path, members["details_path_end"])
        named = next((e.get(keys["connection_guid"]) for e in entries if e.get(keys["connection_type"]) == kind and _at(e, target, keys, members)), None)
        if not named and _signed_on(source, kind, path, members, signed):
            results.append(Match(kind, path, None, None, source.get(members["connectivity"]), reasons["single_sign_on"]))
            continue
        if named or short:
            results.append(_named(kind, path, listed.get(named or short), named or short, reasons, members))
            continue
        chosen = [c for c in connections if _details(c, members).get(members["details_type"]) == kind and _same(c, target, members)]
        chosen = [c for c in chosen if c.get(members["connection_id"]) in recorded] or chosen
        if len(chosen) == 1:
            results.append(_bound(kind, path, chosen[0], members))
        elif not chosen:
            results.append(Match(kind, path, None, None, None, reasons["no_match"]))
        else:
            names = config.listed(str(c.get(members["connection_name"]) or c[members["connection_id"]]) for c in chosen)
            results.append(Match(kind, path, None, None, None, reasons["several_match"].format(names=names)))
    return results


def _details(item: dict, members: dict) -> dict:
    return item.get(members["connection_details"]) or {}


def _signed_on(source: dict, kind: str, path: str, members: dict, signed: dict) -> bool:
    held = source.get(members["connectivity"]) in signed["connectivity"] and kind in signed["types"]
    return held and any(normalize(path, members["details_path_end"]).startswith(start) for start in signed["paths"])


def _same(connection: dict, target: str, members: dict) -> bool:
    return normalize(_details(connection, members).get(members["details_path"]) or "", members["details_path_end"]) == target


def _at(entry: dict, target: str, keys: dict, members: dict) -> bool:
    return normalize(entry.get(keys["connection_path"]) or "", members["details_path_end"]) == target


def _bound(kind: str, path: str, connection: dict, members: dict) -> Match:
    return Match(kind, path, connection[members["connection_id"]], connection.get(members["connection_name"]), connection.get(members["connectivity"]))


def _named(kind: str, path: str, found: dict | None, chosen: str, reasons: dict, members: dict) -> Match:
    if found is None:
        return Match(kind, path, None, None, None, reasons["named_unlisted"].format(connection=chosen))
    return _bound(kind, path, found, members)
