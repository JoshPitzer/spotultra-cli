import re
from dataclasses import dataclass

from ... import config, datafiles
from ...errors import SpecError
from ..model.semantic import Model
from . import pbir


def _values() -> dict:
    return config.data(*datafiles.REPORT_FIELDS)


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_REPORT)["fields"]


def _types() -> dict:
    return config.data(*datafiles.FORMATS_TMDL)["data_types"]


def numeric_types() -> tuple[str, ...]:
    return tuple(_types()[name] for name in config.data(*datafiles.FORMATS_TMDL)["numeric_types"])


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
        return [part.strip() for part in re.split(_values()["patterns"]["top_level_comma"], value) if part.strip()]
    return [value]


class Fields:
    def __init__(self, model: Model, card_suffix: str | None = None):
        self.columns = model.columns()
        self.measures = model.measures()
        self.companions = {m.zero_for: m.name for t in model.tables for m in t.measures if m.zero_for}
        if card_suffix:
            named = {m.name.removesuffix(card_suffix): m.name for t in model.tables for m in t.measures if m.hidden and m.name.endswith(card_suffix)}
            self.companions = {**{base: name for base, name in named.items() if base in self.measures}, **self.companions}
        self.formats = {m.name: m.format or "" for t in model.tables for m in t.measures}
        moment = _types()["datetime"]
        self.date_tables = {r.to_table for r in model.relationships if getattr(self.columns.get((r.to_table, r.to_column)), "type", None) == moment}

    def is_time(self, ref: Ref) -> bool:
        return ref.kind == pbir.names()["query"]["column"] and (ref.type == _types()["datetime"] or ref.entity in self.date_tables)

    def ref(self, text: str) -> Ref:
        query, texts = pbir.names()["query"], _texts()
        match = re.match(_values()["patterns"]["field"], str(text))
        if match:
            key = (match.group(1).strip(), match.group(2))
            if key not in self.columns:
                raise SpecError(texts["unknown_column"].format(table=key[0], column=key[1]))
            return Ref(query["column"], key[0], key[1], self.columns[key].type)
        name = str(text).strip().strip(_values()["measure_brackets"])
        if name not in self.measures:
            raise SpecError(texts["unknown_measure"].format(name=name))
        return Ref(query["measure"], self.measures[name], name, _types()["double"])

    def labelled(self, item) -> tuple[Ref, str | None]:
        if isinstance(item, dict):
            if len(item) != 1:
                raise SpecError(_texts()["labelled"].format(item=item))
            text, label = next(iter(item.items()))
            return self.ref(text), str(label)
        if isinstance(item, str) and item.strip().startswith("{"):
            raise SpecError(_texts()["rename"].format(item=item.strip()))
        return self.ref(item), None

    def sample(self, ref: Ref, samples: dict, units: dict) -> str:
        measure = pbir.names()["query"]["measure"]
        fmt = self.formats.get(ref.prop, "") if ref.kind == measure else ""
        if _values()["percent"] in fmt:
            return str(samples["percent"])
        if any(str(sign) in fmt for sign in units["currency_signs"]) or str(units["currency_word"]).lower() in fmt.lower():
            return str(samples["currency"])
        return str(samples["measure"] if ref.kind == measure else samples["column"])

    def card(self, text: str) -> tuple[Ref, str | None]:
        measure = pbir.names()["query"]["measure"]
        ref = self.ref(text)
        companion = self.companions.get(ref.prop) if ref.kind == measure else None
        if companion is None or companion not in self.measures:
            return ref, None
        return Ref(measure, self.measures[companion], companion, ref.type), ref.prop

    def filter(self, text: str, name: str, visual: bool = False) -> dict:
        syntax = _values()["filter"]
        compared = re.match(_values()["patterns"]["measure_filter"], str(text))
        if compared and compared.group(1) in self.measures:
            return self._measure_filter(text, name, visual, compared)
        match = re.match(_values()["patterns"]["filter"], str(text), re.I)
        if not match:
            raise SpecError(_texts()["filter"].format(text=text))
        ref = self.ref(match.group(1))
        operator = match.group(2).lower()
        raw = [match.group(3).strip()] if operator == syntax["equals"] else [v.strip() for v in match.group(3).split(syntax["separator"])]
        return pbir.categorical_filter(name, ref.entity, ref.prop, [_typed(v, ref.type) for v in raw], negate=operator == syntax["negated"])

    def _measure_filter(self, text: str, name: str, visual: bool, compared: re.Match) -> dict:
        if not visual:
            raise SpecError(_texts()["filter_measure_page"].format(text=text))
        literals, measure, number = pbir.names()["literals"], compared.group(1), compared.group(3)
        literal = literals["number" if literals["decimal_point"] in number else "integer"].format(value=number)
        kind = _values()["filter"]["comparisons"][compared.group(2)]
        return pbir.measure_filter(name, self.measures[measure], measure, kind, literal)

    def top(self, text: str, column: Ref, name: str) -> dict:
        match = re.match(_values()["patterns"]["top"], str(text), re.I)
        if not match:
            raise SpecError(_texts()["top"].format(text=text))
        measure = self.ref(match.group(2))
        if measure.kind != pbir.names()["query"]["measure"]:
            raise SpecError(_texts()["top_measure"].format(text=text))
        return pbir.topn_filter(name, column.entity, column.prop, int(match.group(1)), measure.entity, measure.prop)


def _typed(value: str, data_type: str) -> str:
    literals, types = pbir.names()["literals"], _types()
    if data_type == types["int64"]:
        return literals["integer"].format(value=int(value))
    if data_type in (types["double"], types["decimal"]):
        return literals["number"].format(value=float(value))
    if data_type == types["boolean"]:
        return literals["true_value"] if value.lower() == literals["true_value"] else literals["false_value"]
    return literals["text"].format(value=value.strip(_values()["value_quotes"]).replace(literals["quote"], literals["quote_escaped"]))
