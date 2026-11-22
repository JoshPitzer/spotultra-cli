import string

from .... import config

MESSAGES_PATH = ("messages", "core", "report.yaml")


def object_problems(where: str, objects: object) -> list[str]:
    if not isinstance(objects, dict):
        return [f"`{where}` must be a mapping of Power BI object names"]
    out: list[str] = []
    for name, entries in objects.items():
        if not isinstance(entries, list) or not entries or any(not isinstance(e, dict) or not isinstance(e.get("properties"), dict) for e in entries):
            out.append(f"`{where}.{name}` must be a list of entries, each with `properties`")
        elif any("selector" in e and not isinstance(e["selector"], dict) for e in entries):
            out.append(f"`{where}.{name}`: a `selector` must be a mapping")
    return out


def placeholder_problems(value: object, allowed: set[str], missing: str = " is missing") -> list[str]:
    if not isinstance(value, str) or not value:
        return [missing]
    try:
        parsed = [(f, spec, conv) for _, f, spec, conv in string.Formatter().parse(value) if f is not None]
    except ValueError:
        return [": unbalanced braces"]
    if any(not f for f, _, _ in parsed):
        return [": an empty {} placeholder"]
    if any(spec or conv for _, spec, conv in parsed):
        return [": a placeholder takes no format or conversion"]
    if {f for f, _, _ in parsed} - allowed:
        texts = config.data(*MESSAGES_PATH)["template"]
        return [texts["placeholders"].format(placeholders=config.listed(texts["placeholder"].format(name=name) for name in sorted(allowed)))]
    return []
