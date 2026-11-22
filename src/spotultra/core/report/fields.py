import re
from dataclasses import dataclass

from ... import config
from ...errors import SpecError
from ..model.semantic import Model
from . import pbir

MESSAGES_PATH = ("messages", "core", "report.yaml")
_FIELD = re.compile(r"^\s*'?(.+?)'?\[(.+?)\]\s*$")
_FILTER = re.compile(r"^\s*(.+?\[.+?\])\s+(=|in|not in)\s+(.+)$", re.I)
_TOP_LEVEL_COMMA = re.compile(r",(?![^\[]*\])")
_TOP = re.compile(r"^\s*(\d+)\s+by\s+(.+?)\s*$", re.I)


@dataclass(frozen=True)
class Ref:
    kind: str
    entity: str
    prop: str
    type: str

    def field(self) -> dict:
        return pbir.field(self.kind, self.entity, self.prop)

    def projection(self, label: str | None = None) -> dict:
        return pbir.projection(self.kind, self.entity, self.prop, label)


def field_list(value) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return [part.strip() for part in _TOP_LEVEL_COMMA.split(value) if part.strip()]
    return [value]


class Fields:
    def __init__(self, model: Model):
        self.columns = model.columns()
        self.measures = model.measures()
        self.companions = {m.zero_for: m.name for t in model.tables for m in t.measures if m.zero_for}
        self.formats = {m.name: m.format or "" for t in model.tables for m in t.measures}
        self.date_tables = {r.to_table for r in model.relationships if getattr(self.columns.get((r.to_table, r.to_column)), "type", None) == "dateTime"}

    def is_time(self, ref: Ref) -> bool:
        return ref.kind == "Column" and (ref.type == "dateTime" or ref.entity in self.date_tables)

    def ref(self, text: str) -> Ref:
        match = _FIELD.match(str(text))
        if match:
            key = (match.group(1).strip(), match.group(2))
            if key not in self.columns:
                raise SpecError(f"unknown column {key[0]}[{key[1]}]")
            return Ref("Column", key[0], key[1], self.columns[key].type)
        name = str(text).strip().strip("[]")
        if name not in self.measures:
            raise SpecError(f"unknown measure '{name}' (write columns as Table[Column])")
        return Ref("Measure", self.measures[name], name, "double")

    def labelled(self, item) -> tuple[Ref, str | None]:
        if isinstance(item, dict):
            if len(item) != 1:
                raise SpecError(f"{item}: write a labelled field as {{Field: Label}}")
            text, label = next(iter(item.items()))
            return self.ref(text), str(label)
        if isinstance(item, str) and item.strip().startswith("{"):
            raise SpecError(
                f"{item.strip()}: a rename inside a comma-separated string is read as a name; write the fields as a YAML list, e.g. [Revenue, {item.strip()}]"
            )
        return self.ref(item), None

    def sample(self, ref: Ref, samples: dict, units: dict) -> str:
        fmt = self.formats.get(ref.prop, "") if ref.kind == "Measure" else ""
        if "%" in fmt:
            return str(samples["percent"])
        if any(str(sign) in fmt for sign in units["currency_signs"]) or str(units["currency_word"]).lower() in fmt.lower():
            return str(samples["currency"])
        return str(samples["measure"] if ref.kind == "Measure" else samples["column"])

    def card(self, text: str) -> tuple[Ref, str | None]:
        ref = self.ref(text)
        companion = self.companions.get(ref.prop) if ref.kind == "Measure" else None
        if companion is None or companion not in self.measures:
            return ref, None
        return Ref("Measure", self.measures[companion], companion, ref.type), ref.prop

    def filter(self, text: str, name: str) -> dict:
        match = _FILTER.match(str(text))
        if not match:
            raise SpecError(config.data(*MESSAGES_PATH)["fields"]["filter"].format(text=text))
        ref = self.ref(match.group(1))
        operator = match.group(2).lower()
        raw = [match.group(3).strip()] if operator == "=" else [v.strip() for v in match.group(3).split(",")]
        return pbir.categorical_filter(name, ref.entity, ref.prop, [_typed(v, ref.type) for v in raw], negate=operator == "not in")

    def top(self, text: str, column: Ref, name: str) -> dict:
        match = _TOP.match(str(text))
        if not match:
            raise SpecError(f"top '{text}': use 'top: 10 by Measure'")
        measure = self.ref(match.group(2))
        if measure.kind != "Measure":
            raise SpecError(f"top '{text}': rank by a measure, not a column")
        return pbir.topn_filter(name, column.entity, column.prop, int(match.group(1)), measure.entity, measure.prop)


def _typed(value: str, data_type: str) -> str:
    if data_type == "int64":
        return f"{int(value)}L"
    if data_type in ("double", "decimal"):
        return f"{float(value)}D"
    if data_type == "boolean":
        return "true" if value.lower() == "true" else "false"
    return "'" + value.strip("'\"").replace("'", "''") + "'"
