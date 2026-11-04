import re
from dataclasses import dataclass, field

from ...errors import SpecError

SLOT = re.compile(r"^\{\{\s*([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*)\s*\}\}$")
RULE_SECTIONS = ("card_zero", "grid_cost", "recency", "labels", "slicers", "limits", "behaviour", "prior_year")
STYLE_KINDS = (
    "wording",
    "text_runs",
    "page",
    "container",
    "page_title",
    "text",
    "banner",
    "slicer",
    "headline",
    "card",
    "strip",
    "trend",
    "reference_labels",
    "button",
    "button_active",
    "grid",
    "heatmap",
    "chart",
    "reference_line",
)


@dataclass(frozen=True)
class Theme:
    name: str
    data_colors: list[str]
    colors: dict[str, str]
    fonts: dict[str, object]
    layout: dict[str, object]
    power_bi: dict = field(default_factory=dict)
    styles: dict = field(default_factory=dict)

    @classmethod
    def from_data(cls, base: dict, override: dict | None = None, power_bi: dict | None = None, styles: dict | None = None) -> "Theme":
        data = merged(base, override)
        return cls(data["name"], data["data_colors"], data["colors"], data["fonts"], data["layout"], power_bi or {}, styles or {})

    def style(self, kind: str) -> dict:
        section = self.styles.get(kind)
        if not isinstance(section, dict):
            raise SpecError(f"styles.yaml has no `{kind}` section")
        return fill(section, self.values())

    def color(self, key: str) -> str:
        return self.colors[key]

    def font(self, key: str):
        return self.fonts[key]

    def size(self, key: str) -> int:
        return int(self.layout[key])

    def ratio(self, key: str) -> float:
        return float(self.layout[key])

    @property
    def fit(self) -> dict:
        return self.layout["fit"]

    def row_height(self, kind: str) -> int:
        return int(self.layout["row_heights"][kind])

    def tooltip_row_height(self, kind: str) -> int:
        return int(self.layout["tooltip_row_heights"][kind])

    def values(self) -> dict:
        return {"name": self.name, "data_colors": self.data_colors, "colors": self.colors, "fonts": self.fonts, "layout": self.layout}

    def power_bi_theme(self) -> dict:
        return fill(self.power_bi, self.values())


def merged(base: dict, override: dict | None) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in base.items()}
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key].update(value)
        else:
            out[key] = value
    return out


def fill(structure: dict, values: dict) -> dict:
    missing: list[str] = []
    filled = _fill(structure, values, "", missing)
    if missing:
        raise SpecError("\n".join(missing))
    return filled


def problems(structure: object, values: dict) -> list[str]:
    if not isinstance(structure, dict):
        return ["the Power BI theme must be a mapping"]
    missing: list[str] = []
    filled = _fill(structure, values, "", missing)
    if missing:
        return missing
    found = []
    if not filled.get("name"):
        found.append("`name` is missing")
    if not isinstance(filled.get("dataColors"), list) or not filled["dataColors"]:
        found.append("`dataColors` must be a list of colours")
    return found


def style_problems(structure: object, values: dict) -> list[str]:
    if not isinstance(structure, dict):
        return ["the styles must be a mapping of sections"]
    found = [f"`{kind}` section is missing" for kind in STYLE_KINDS if not isinstance(structure.get(kind), dict)]
    missing: list[str] = []
    _fill(structure, values, "", missing)
    return found + missing


def _fill(node, values: dict, where: str, missing: list[str]):
    if isinstance(node, dict):
        return {k: _fill(v, values, f"{where}.{k}" if where else str(k), missing) for k, v in node.items()}
    if isinstance(node, list):
        return [_fill(v, values, f"{where}[{i}]", missing) for i, v in enumerate(node)]
    if isinstance(node, str):
        match = SLOT.match(node)
        if match:
            found, value = _lookup(values, match.group(1))
            if not found:
                missing.append(f"{where}: slot {node} names no theme value")
                return node
            return value
    return node


def _lookup(values: dict, path: str) -> tuple[bool, object]:
    node: object = values
    for part in path.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return False, None
    return True, node


def rule_problems(structure: object) -> list[str]:
    if not isinstance(structure, dict):
        return ["the rules must be a mapping of sections"]
    return [f"`{section}` section is missing" for section in RULE_SECTIONS if not isinstance(structure.get(section), dict)]
