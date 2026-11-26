from .. import config, datafiles


def _spec() -> dict:
    return config.data(*datafiles.AUTHORING_RULES)


def _files() -> list[tuple[dict, dict, list[str] | None]]:
    spec = _spec()
    found = []
    for entry in spec["scope"]:
        messages = config.data(*getattr(datafiles, entry["file"]))
        found.append((messages, messages.get(spec["key"]) or {}, entry.get("sections")))
    return found


def statements(group: str) -> dict[str, list[str]]:
    spec, out = _spec(), {}
    for _, rules, _ in _files():
        stated = rules.get(spec["stated"]) or {}
        for shown in spec["shown"][group]:
            for section, held in (stated.get(shown) or {}).items():
                out.setdefault(section, []).extend(held.values())
    return out


def lines(group: str, **values) -> list[str]:
    spec, grouped = _spec(), {}
    for section, held in statements(group).items():
        shown = [spec["line"].format(rule=text.format(**values)) for each in held if (text := _applies(each, values, spec)) is not None]
        grouped.setdefault(spec["headings"][group][section], []).extend(shown)
    out = [spec["heading"]]
    for heading, shown in grouped.items():
        out += [spec["section"].format(heading=heading), *shown] if shown else []
    return out


def _applies(entry, values: dict, spec: dict) -> str | None:
    if not isinstance(entry, dict):
        return entry
    found = values
    for part in entry.get(spec["when"]) or []:
        found = found.get(part) if isinstance(found, dict) else None
    return entry[spec["rule"]] if found else None


def groups(leaf: str) -> list[str]:
    return list(_spec()["leaves"].get(leaf) or [])


def printed_by(command: str) -> str:
    return _spec()["commands"][command]


def pointer(leaf: str) -> str | None:
    command = _spec()["pointers"].get(leaf)
    return _spec()["pointer"].format(command=command) if command else None


def pointed(leaf: str) -> str | None:
    command = _spec()["pointers"].get(leaf)
    return printed_by(command) if command else None


def unavailable() -> str:
    return _spec()["no_catalog"]


def uncovered() -> list[str]:
    missing = []
    for messages, rules, sections in _files():
        covered = _covered(rules)
        for section in sections or [k for k in messages if k != _spec()["key"]]:
            for key in messages.get(section) or {}:
                if (section, None) not in covered and (section, key) not in covered:
                    missing.append(_path(section, key))
    return missing


def stale() -> list[str]:
    found = []
    for messages, rules, sections in _files():
        for section, key in _covered(rules):
            held = messages.get(section)
            if (sections is not None and section not in sections) or not isinstance(held, dict) or (key is not None and key not in held):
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


def _covered(rules: dict) -> set[tuple[str, str | None]]:
    return set(_entries(rules))


def _entries(rules: dict) -> list[tuple[str, str | None]]:
    spec = _spec()
    found = []
    for groups in (rules.get(spec["stated"]) or {}).values():
        for section, held in (groups or {}).items():
            found += [(section, key) for key in held]
    for sections in (rules.get(spec["unstated"]) or {}).values():
        for section, keys in sections.items():
            found += [(section, None)] if keys == spec["whole"] else [(section, key) for key in keys]
    return found


def _path(section: str, key: str | None) -> str:
    return section if key is None else _spec()["path"].format(section=section, key=key)
