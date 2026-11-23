import math
import re

from .... import config

PATTERNS_PATH = ("report", "patterns.yaml")
THEME_PATH = ("report", "theme.yaml")
COLOUR = re.compile(config.data(*PATTERNS_PATH)["anchored_hex_colour"])


def colour(value: object) -> bool:
    return isinstance(value, str) and bool(COLOUR.match(value))


def mode(value: object) -> bool:
    if isinstance(value, str) and value:
        return True
    if not isinstance(value, dict) or ("mode" in value) == ("visual" in value):
        return False
    named = value.get("mode", value.get("visual"))
    return (
        isinstance(named, str)
        and bool(named)
        and all(isinstance(value.get(part, {}), dict) for part in ("objects", "container"))
        and set(value) <= ({"mode", "objects"} if "mode" in value else {"visual", "objects", "container"})
    )


def positive(value: object) -> bool:
    return number(value) and value > 0


def whole(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def texts(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def at(data: dict, path: str) -> object:
    node: object = data
    for part in path.split(config.data(*THEME_PATH)["slots"]["separator"]):
        node = node.get(part) if isinstance(node, dict) else None
    return node
