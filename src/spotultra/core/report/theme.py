import re
from dataclasses import dataclass, field

from ... import config
from ...errors import SpecError

MESSAGES_PATH = ("messages", "core", "report.yaml")
VALUES_PATH = ("report", "theme.yaml")
PBIR_PATH = ("formats", "pbir.yaml")
PBIR_VALUES_PATH = ("report", "pbir.yaml")
SLOT = re.compile(config.data(*VALUES_PATH)["slots"]["pattern"])
RULE_SECTIONS = tuple(config.data(*VALUES_PATH)["rule_sections"])
STYLE_KINDS = tuple(config.data(*VALUES_PATH)["style_kinds"])
THEME_KEYS = tuple(config.data(*VALUES_PATH)["theme_keys"])
OVERRIDE_KEYS = (*THEME_KEYS, *config.data(*VALUES_PATH)["override_extra_keys"])


@dataclass(frozen=True)
class Theme:
    name: str
    data_colors: list[str]
    colors: dict[str, str]
    fonts: dict[str, object]
    layout: dict[str, object]
    brand: dict[str, object] = field(default_factory=dict)
    power_bi: dict = field(default_factory=dict)
    styles: dict = field(default_factory=dict)

    @classmethod
    def from_data(cls, theme: dict, layout: dict, override: dict | None = None, power_bi: dict | None = None, styles: dict | None = None) -> "Theme":
        data = values_of(theme, layout, override)
        return cls(data["name"], data["data_colors"], data["colors"], data["fonts"], data["layout"], data["brand"], power_bi or {}, styles or {})

    def style(self, kind: str) -> dict:
        section = self.styles.get(kind)
        if not isinstance(section, dict):
            raise SpecError(_texts()["style"].format(kind=kind))
        return fill(section, self.values())

    def color(self, key: str) -> str:
        return self.colors[key]

    def font(self, key: str):
        return self.fonts[key]

    @property
    def fit(self) -> dict:
        return self.layout["fit"]

    def resolve(self, text: str) -> str:
        return str(fill({"value": text}, self.values())["value"])

    def values(self) -> dict:
        return {"name": self.name, "data_colors": self.data_colors, "colors": self.colors, "fonts": self.fonts, "brand": self.brand, "layout": self.layout}

    def power_bi_theme(self) -> dict:
        return fill(self.power_bi, self.values())


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["theme"]


def values_of(theme: dict, layout: dict, override: dict | None = None) -> dict:
    return merged({**theme, "layout": layout}, override)


def merged(base: dict, override: dict | None) -> dict:
    out = {k: (merged(v, None) if isinstance(v, dict) else v) for k, v in base.items()}
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merged(out[key], value)
        else:
            out[key] = value
    return out


def fill(structure: dict, values: dict) -> dict:
    missing: list[str] = []
    filled = fill_value(structure, values, "", missing)
    if missing:
        raise SpecError(config.listed(missing))
    return filled


def problems(structure: object, values: dict) -> list[str]:
    if not isinstance(structure, dict):
        return [_texts()["power_bi"]]
    missing: list[str] = []
    filled = fill_value(structure, values, "", missing)
    if missing:
        return missing
    colors = config.data(*PBIR_PATH)["theme"]["data_colors"]
    if not isinstance(filled.get(colors), list) or not filled[colors]:
        return [_texts()["data_colors"]]
    return []


def style_problems(structure: object, values: dict) -> list[str]:
    if not isinstance(structure, dict):
        return [_texts()["styles"]]
    found = [_texts()["section"].format(section=kind) for kind in STYLE_KINDS if not isinstance(structure.get(kind), dict)]
    missing: list[str] = []
    fill_value(structure, values, "", missing)
    return found + missing


def fill_value(node, values: dict, where: str, missing: list[str]):
    if isinstance(node, dict):
        member = config.data(*PBIR_VALUES_PATH)["styled"]["member"]
        return {k: fill_value(v, values, member.format(where=where, key=k) if where else str(k), missing) for k, v in node.items()}
    slots = config.data(*VALUES_PATH)["slots"]
    if isinstance(node, list):
        return [fill_value(v, values, slots["index"].format(where=where, index=i), missing) for i, v in enumerate(node)]
    if isinstance(node, str):
        match = SLOT.match(node)
        if match:
            found, value = _lookup(values, match.group(1))
            if not found:
                missing.append(_texts()["slot_missing"].format(where=where, node=node))
                return node
            if isinstance(value, dict):
                missing.append(_texts()["slot_mapping"].format(where=where, node=node))
                return node
            return value
        if slots["open"] in node or slots["close"] in node:
            missing.append(_texts()["slot_whole"].format(where=where, node=node))
    return node


def _lookup(values: dict, path: str) -> tuple[bool, object]:
    node: object = values
    for part in path.split(config.data(*VALUES_PATH)["slots"]["separator"]):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return False, None
    return True, node


def rule_problems(structure: object) -> list[str]:
    if not isinstance(structure, dict):
        return [_texts()["rules"]]
    return [_texts()["section"].format(section=section) for section in RULE_SECTIONS if not isinstance(structure.get(section), dict)]
