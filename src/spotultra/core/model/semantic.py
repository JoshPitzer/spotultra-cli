from dataclasses import dataclass, field


@dataclass
class Column:
    name: str
    type: str = "string"
    expr: str | None = None
    format: str | None = None
    hidden: bool = False
    folder: str | None = None
    category: str | None = None
    summarize: str = "none"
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
    culture: str = "en-US"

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
        return {"measures": len(self.measures()) - companions, **({"card_companions": companions} if companions else {})}
