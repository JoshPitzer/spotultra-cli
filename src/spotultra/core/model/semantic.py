from dataclasses import dataclass, field

from ... import config

FORMAT_PATH = ("formats", "tmdl.yaml")
LAYOUT_PATH = ("exchange", "layout.yaml")


def _storage() -> dict:
    return config.data(*FORMAT_PATH)


def _string() -> str:
    return _storage()["data_types"]["string"]


def _summarize() -> str:
    return _storage()["column_defaults"]["summarize"]


def _culture() -> str:
    return _storage()["model_defaults"]["culture"]


@dataclass
class Column:
    name: str
    type: str = field(default_factory=_string)
    expr: str | None = None
    format: str | None = None
    hidden: bool = False
    folder: str | None = None
    category: str | None = None
    summarize: str = field(default_factory=_summarize)
    sort_by: str | None = None
    desc: str | None = None
    source: str | None = None


@dataclass
class Measure:
    name: str
    expr: str
    format: str | None = None
    folder: str | None = None
    hidden: bool = False
    desc: str | None = None
    zero_for: str | None = None


@dataclass
class RefreshPolicy:
    rolling_granularity: str
    rolling_periods: int
    incremental_granularity: str
    incremental_periods: int
    offset: int | None = None
    polling: str | None = None
    hybrid: bool = False
    filter: str | None = None


@dataclass
class Table:
    name: str
    m: str
    columns: list[Column] = field(default_factory=list)
    measures: list[Measure] = field(default_factory=list)
    hidden: bool = False
    desc: str | None = None
    mode: str | None = None
    entity: str | None = None
    schema: str | None = None
    expression: str | None = None
    policy: RefreshPolicy | None = None
    dax: str | None = None
    fields: list | None = None


@dataclass
class Relationship:
    from_table: str
    from_column: str
    to_table: str
    to_column: str
    active: bool = True
    both_directions: bool = False


@dataclass
class Model:
    name: str
    tables: list[Table]
    expressions: dict[str, str] = field(default_factory=dict)
    relationships: list[Relationship] = field(default_factory=list)
    culture: str = field(default_factory=_culture)

    def table(self, name: str) -> Table | None:
        return next((t for t in self.tables if t.name == name), None)

    def columns(self) -> dict[tuple[str, str], Column]:
        return {(t.name, c.name): c for t in self.tables for c in t.columns}

    def measures(self) -> dict[str, str]:
        return {m.name: t.name for t in self.tables for m in t.measures}

    def companions(self) -> dict[str, str]:
        return {m.zero_for: m.name for t in self.tables for m in t.measures if m.zero_for}

    def counts(self) -> dict[str, int]:
        companions = len(self.companions())
        keys = config.data(*LAYOUT_PATH)["result"]
        return {keys["measures"]: len(self.measures()) - companions, **({keys["card_companions"]: companions} if companions else {})}
