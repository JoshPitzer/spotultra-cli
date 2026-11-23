import string

from .... import config

MESSAGES_PATH = ("messages", "core", "report.yaml")


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["template"]


def object_problems(where: str, objects: object) -> list[str]:
    texts = _texts()
    if not isinstance(objects, dict):
        return [texts["object_mapping"].format(where=where)]
    out: list[str] = []
    for name, entries in objects.items():
        if not isinstance(entries, list) or not entries or any(not isinstance(e, dict) or not isinstance(e.get("properties"), dict) for e in entries):
            out.append(texts["object_entries"].format(where=where, name=name))
        elif any("selector" in e and not isinstance(e["selector"], dict) for e in entries):
            out.append(texts["object_selector"].format(where=where, name=name))
    return out


def placeholder_problems(value: object, allowed: set[str], missing: str | None = None) -> list[str]:
    texts = _texts()
    if not isinstance(value, str) or not value:
        return [texts["missing"] if missing is None else missing]
    try:
        parsed = [(f, spec, conv) for _, f, spec, conv in string.Formatter().parse(value) if f is not None]
    except ValueError:
        return [texts["placeholder_braces"]]
    if any(not f for f, _, _ in parsed):
        return [texts["placeholder_empty"]]
    if any(spec or conv for _, spec, conv in parsed):
        return [texts["placeholder_spec"]]
    if {f for f, _, _ in parsed} - allowed:
        return [texts["placeholders"].format(placeholders=config.listed(texts["placeholder"].format(name=name) for name in sorted(allowed)))]
    return []
