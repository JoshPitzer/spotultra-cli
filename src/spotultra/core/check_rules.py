import re

from .. import config, datafiles


def _spec() -> dict:
    return config.data(*datafiles.CHECK_RULES)


def _files() -> list[tuple[dict, dict, list[str] | None]]:
    spec = _spec()
    found = []
    for entry in spec["scope"]:
        messages = config.data(*entry["file"])
        found.append((messages, messages.get(spec["key"]) or {}, entry.get("sections")))
    return found


def scoped() -> list[tuple[tuple[str, ...], list[str] | None]]:
    return [(tuple(entry["file"]), entry.get("sections")) for entry in _spec()["scope"]]


def statements(group: str) -> list:
    spec, out = _spec(), []
    for _, rules, _ in _files():
        stated = rules.get(spec["stated"]) or {}
        for shown in spec["shown"][group]:
            for held in (stated.get(shown) or {}).values():
                out.extend(held.values())
    return out


def lines(group: str, **values) -> list[str]:
    spec = _spec()
    rules = [spec["line"].format(rule=text.format(**values)) for each in statements(group) if (text := _applies(each, values, spec)) is not None]
    return [spec["heading"], *(rules or [spec["empty"]])]


def groups(leaf: str) -> list[str]:
    return list(_spec()["leaves"].get(leaf) or [])


def printed_by(command: str) -> str:
    return _spec()["commands"][command]


def pointed(leaf: str) -> str | None:
    command = _spec()["pointers"].get(leaf)
    return printed_by(command) if command else None


def shown_by(leaf: str) -> list[str]:
    group = pointed(leaf)
    return [group] if group else groups(leaf)


def pointer(section: str) -> str:
    return _spec()["pointer"].format(section=section)


def unavailable() -> str:
    return _spec()["no_catalog"]


def uncovered() -> list[str]:
    missing = []
    for messages, rules, sections in _files():
        covered = set(_entries(rules))
        for section in sections or [k for k in messages if k != _spec()["key"]]:
            held = messages.get(section)
            keys = list(held) if isinstance(held, dict) else [None]
            missing += [_path(section, key) for key in keys if (section, None) not in covered and (section, key) not in covered]
    return missing


def stale() -> list[str]:
    found = []
    for messages, rules, sections in _files():
        for section, key in _entries(rules):
            held = messages.get(section)
            present = section in messages and (key is None or (isinstance(held, dict) and key in held))
            if (sections is not None and section not in sections) or not present:
                found.append(_path(section, key))
    return found


def doubled() -> list[str]:
    found = []
    for _, rules, _ in _files():
        seen: dict = {}
        for each in _entries(rules):
            seen[each] = seen.get(each, 0) + 1
        found += [_path(*each) for each, count in seen.items() if count > 1]
    return found


def unknown_reasons() -> list[str]:
    reasons = _spec()["reasons"]
    return [reason for _, rules, _ in _files() for reason in rules.get(_spec()["unstated"]) or {} if reason not in reasons]


def dangling() -> list[str]:
    spec = _spec()
    stated = {
        (section, key) for _, rules, _ in _files() for held in (rules.get(spec["stated"]) or {}).values() for section, keys in held.items() for key in keys
    }
    found = []
    for _, rules, _ in _files():
        for section, targets in ((rules.get(spec["unstated"]) or {}).get(spec["same"]) or {}).items():
            for key, target in targets.items() if isinstance(targets, dict) else []:
                match = re.fullmatch(spec["target"], str(target))
                if match is None or (match["section"], match["key"]) not in stated:
                    found.append(_path(section, key))
            if not isinstance(targets, dict):
                found.append(section)
    return found


def _applies(entry, values: dict, spec: dict) -> str | None:
    if not isinstance(entry, dict):
        return entry
    found = values
    for part in entry.get(spec["when"]) or []:
        found = found.get(part) if isinstance(found, dict) else None
    return entry[spec["rule"]] if found else None


def _entries(rules: dict) -> list[tuple[str, str | None]]:
    spec = _spec()
    found = []
    for groups_of in (rules.get(spec["stated"]) or {}).values():
        for section, held in (groups_of or {}).items():
            found += [(section, key) for key in held]
    for sections in (rules.get(spec["unstated"]) or {}).values():
        for section, keys in sections.items():
            found += [(section, None)] if keys == spec["whole"] else [(section, key) for key in keys]
    return found


def _path(section: str, key: str | None) -> str:
    return section if key is None else _spec()["path"].format(section=section, key=key)
