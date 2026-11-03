import json
from dataclasses import dataclass
from pathlib import Path

from .. import dax


@dataclass(frozen=True)
class Visual:
    page: str
    type: str
    title: str | None
    name: str
    fields: tuple[str, ...]
    measures: tuple[str, ...]


def visual_queries(report_dir: Path):
    for visual, columns, measures, filters in _visuals(report_dir):
        yield visual, _query(columns, measures, filters)


def grouped_queries(report_dir: Path) -> list[dict]:
    units, groups = [], {}
    for visual, columns, measures, filters in _visuals(report_dir):
        single = _query(columns, measures, filters)
        if columns:
            units.append({"query": single, "visuals": [{"visual": visual, "query": single, "aliases": None}]})
            continue
        key = tuple(sorted(filters))
        if key not in groups:
            groups[key] = {"filters": filters, "measures": [], "visuals": []}
            units.append(groups[key])
        group = groups[key]
        aliases = []
        for m in measures:
            if m not in group["measures"]:
                group["measures"].append(m)
            aliases.append(f"m{group['measures'].index(m)}")
        group["visuals"].append({"visual": visual, "query": single, "aliases": aliases})
    for unit in units:
        if "filters" in unit:
            unit["query"] = _row(unit["measures"], unit.pop("filters"))
            del unit["measures"]
    return units


def _visuals(report_dir: Path):
    for page_file in sorted(Path(report_dir, "definition", "pages").glob("*/page.json")):
        page = json.loads(page_file.read_text())
        page_filters = _filters(page)
        for visual_file in sorted(page_file.parent.glob("visuals/*/visual.json")):
            visual = json.loads(visual_file.read_text())
            state = visual["visual"].get("query", {}).get("queryState")
            if not state or visual["visual"]["visualType"] == "slicer":
                continue
            described, columns, measures = _describe(page["displayName"], visual, state)
            yield described, columns, measures, page_filters + _filters(visual)


def _describe(page: str, visual: dict, state: dict) -> tuple[Visual, list[str], list[str]]:
    refs = [_ref(p["field"]) for role in state.values() for p in role["projections"]]
    columns = [ref for kind, _, ref in refs if kind == "Column"]
    measures = [(prop, ref) for kind, prop, ref in refs if kind == "Measure"]
    described = Visual(
        page=page,
        type=visual["visual"]["visualType"],
        title=_title(visual["visual"]),
        name=visual["name"],
        fields=tuple(prop for _, prop, _ in refs),
        measures=tuple(prop for prop, _ in measures),
    )
    return described, columns, [ref for _, ref in measures]


def _query(columns: list[str], measures: list[str], filters: list[str]) -> str:
    if columns:
        named = [f'"m{i}", {m}' for i, m in enumerate(measures)]
        return f"EVALUATE TOPN(5, SUMMARIZECOLUMNS({', '.join(columns + filters + named)}))"
    return _row(measures, filters)


def _row(measures: list[str], filters: list[str]) -> str:
    named = [f'"m{i}", {m}' for i, m in enumerate(measures)]
    return f"EVALUATE CALCULATETABLE(ROW({', '.join(named)}){''.join(', ' + f for f in filters)})"


def _ref(fx: dict) -> tuple[str, str, str]:
    kind = "Column" if "Column" in fx else "Measure"
    entity, prop = fx[kind]["Expression"]["SourceRef"]["Entity"], fx[kind]["Property"]
    return kind, prop, dax.column(entity, prop) if kind == "Column" else f"[{prop}]"


def _title(visual: dict) -> str | None:
    titles = visual.get("visualContainerObjects", {}).get("title") or [{}]
    literal = titles[0].get("properties", {}).get("text", {}).get("expr", {}).get("Literal", {}).get("Value")
    return _unquote(literal) if literal else None


def _filters(container: dict) -> list[str]:
    out = []
    for f in container.get("filterConfig", {}).get("filters", []):
        if "filter" not in f or f.get("type") == "TopN":
            continue
        condition = f["filter"]["Where"][0]["Condition"]
        negate = "Not" in condition
        condition = condition["Not"]["Expression"] if negate else condition
        column = f["field"]["Column"]
        ref = dax.column(column["Expression"]["SourceRef"]["Entity"], column["Property"])
        values = ", ".join(_value(v[0]["Literal"]["Value"]) for v in condition["In"]["Values"])
        out.append(f"KEEPFILTERS(FILTER(ALL({ref}), {'NOT ' if negate else ''}{ref} IN {{{values}}}))")
    return out


def _value(literal: str) -> str:
    if literal in ("true", "false"):
        return literal.upper() + "()"
    if literal[-1:] in ("L", "D") and literal[:-1].replace(".", "", 1).lstrip("-").isdigit():
        return literal[:-1]
    return dax.string(_unquote(literal))


def _unquote(literal: str) -> str:
    return literal.strip("'").replace("''", "'")
