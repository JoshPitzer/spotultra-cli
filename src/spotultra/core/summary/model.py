from dataclasses import dataclass, field

from . import tmdl

AUTO_DATE = ("LocalDateTable_", "DateTableTemplate_")


@dataclass
class Column:
    name: str
    type: str
    expr: str | None = None
    hidden: bool = False
    desc: str = ""


@dataclass
class Measure:
    name: str
    expr: str
    format: str = ""
    folder: str = ""
    hidden: bool = False
    desc: str = ""
    dynamic_format: bool = False


@dataclass
class Table:
    name: str
    kind: str
    source: str = ""
    file: str = ""
    hidden: bool = False
    desc: str = ""
    columns: list[Column] = field(default_factory=list)
    measures: list[Measure] = field(default_factory=list)
    hierarchies: list[str] = field(default_factory=list)
    items: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Relationship:
    source: str
    target: str
    cardinality: str
    both: bool
    active: bool


@dataclass
class Model:
    tables: list[Table] = field(default_factory=list)
    relationships: list[Relationship] = field(default_factory=list)
    expressions: list[tuple[str, str]] = field(default_factory=list)
    functions: list[tuple[str, str, str]] = field(default_factory=list)
    roles: list[tuple[str, list[tuple[str, str]]]] = field(default_factory=list)
    auto_dates: int = 0

    def measures(self) -> list[Measure]:
        return [m for t in self.tables for m in t.measures]


def read(files: dict[str, str]) -> Model:
    model = Model()
    for path in sorted(files):
        nodes = tmdl.parse(files[path])
        if path.startswith("definition/tables/"):
            for node in (n for n in nodes if n.kind == "table"):
                if node.name.startswith(AUTO_DATE) or node.flag("showAsVariationsOnly"):
                    model.auto_dates += 1
                else:
                    model.tables.append(_table(node, path))
        elif path == "definition/relationships.tmdl":
            model.relationships += [r for r in (_relationship(n) for n in nodes if n.kind == "relationship") if r]
        elif path == "definition/expressions.tmdl":
            model.expressions += [(n.name, n.expr or "") for n in nodes if n.kind == "expression"]
        elif path == "definition/functions.tmdl":
            model.functions += [(n.name, n.expr or "", n.desc) for n in nodes if n.kind == "function"]
        elif path.startswith("definition/roles/"):
            model.roles += [(n.name, [(p.name, p.expr or "") for p in n.all("tablePermission")]) for n in nodes if n.kind == "role"]
    return model


def _table(node: tmdl.Node, path: str) -> Table:
    partitions = node.all("partition")
    source = partitions[0].first("source") if partitions else None
    kind = partitions[0].props.get("mode", "import") if partitions else "import"
    if partitions and partitions[0].expr == "calculated":
        kind = "calculated"
    if any(c.first("extendedProperty") and c.first("extendedProperty").name == "ParameterMetadata" for c in node.all("column")):
        kind = "field parameter"
    group = node.first("calculationGroup")
    if group:
        kind = "calculation group"
    table = Table(node.name, kind, (source.expr or "") if source else "", path, node.flag("isHidden"), node.desc)
    if len(partitions) > 1:
        table.kind += f", {len(partitions)} partitions"
    table.columns = [Column(c.name, c.props.get("dataType", "calculated" if c.expr else ""), c.expr, c.flag("isHidden"), c.desc) for c in node.all("column")]
    table.measures = [_measure(m) for m in node.all("measure")]
    table.hierarchies = [f"{h.name} ({' > '.join(lv.props.get('column', lv.name) for lv in h.all('level'))})" for h in node.all("hierarchy")]
    table.items = [(i.name, i.expr or "") for i in group.all("calculationItem")] if group else []
    return table


def _measure(node: tmdl.Node) -> Measure:
    return Measure(
        node.name,
        node.expr or "",
        node.props.get("formatString", ""),
        node.props.get("displayFolder", ""),
        node.flag("isHidden"),
        node.desc,
        node.first("formatStringDefinition") is not None,
    )


def _relationship(node: tmdl.Node) -> Relationship | None:
    if "fromColumn" not in node.props or "toColumn" not in node.props:
        return None
    target = tmdl.column_ref(node.props["toColumn"])
    if target.startswith(AUTO_DATE):
        return None
    ends = {"many": "*", "one": "1"}
    cardinality = f"{ends.get(node.props.get('fromCardinality', 'many'), '*')}:{ends.get(node.props.get('toCardinality', 'one'), '1')}"
    both = node.props.get("crossFilteringBehavior") == "bothDirections"
    return Relationship(tmdl.column_ref(node.props["fromColumn"]), target, cardinality, both, node.props.get("isActive", "true") != "false")
