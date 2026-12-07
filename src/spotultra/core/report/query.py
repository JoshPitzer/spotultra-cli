import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ... import config, datafiles, textfiles
from .. import dax, pbip


@dataclass(frozen=True)
class Visual:
    page: str
    type: str
    title: str | None
    name: str
    fields: tuple[str, ...]
    measures: tuple[str, ...]


def _names() -> dict:
    return config.data(*datafiles.FORMATS_PBIR)


def _forms() -> dict:
    return config.data(*datafiles.LANGUAGES_DAX)["visual_queries"]


def visual_queries(report_dir: Path):
    for visual, columns, measures, filters in _visuals(report_dir):
        yield visual, _query(columns, measures, filters)


def grouped_queries(report_dir: Path) -> list[dict]:
    alias = _forms()["alias"]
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
            aliases.append(alias.format(index=group["measures"].index(m)))
        group["visuals"].append({"visual": visual, "query": single, "aliases": aliases})
    for unit in units:
        if "filters" in unit:
            unit["query"] = _row(unit["measures"], unit.pop("filters"))
            del unit["measures"]
    return units


def slicer_defaults(report_dir: Path) -> int:
    names = _names()
    keys, held = names["filter"], names["filter_config"]
    form = config.data(*datafiles.REPORT_PAGE)["ids"]["slicer_filter"]
    count = 0
    for page, visuals in report_pages(report_dir):
        for visual in visuals:
            name = form.format(page_id=page[names["page"]["name"]], visual=visual[names["visual"]["name"]])
            count += sum(f.get(keys["name"]) == name for f in visual.get(held["property"], {}).get(held["filters"], []))
    return count


def report_contents(report_dir: Path) -> tuple[dict | None, list[tuple[dict, list[dict]]]]:
    files = _names()["files"]
    stored = pbip.files(Path(report_dir))
    pages_dir = PurePosixPath(files["definition_folder"], files["pages_folder"])
    listing_path = (pages_dir / files["pages"]).as_posix()
    listing = _loaded(stored[listing_path]) if listing_path in stored else None
    pages = []
    for page_path in sorted(p for p in stored if PurePosixPath(p).name == files["page"] and PurePosixPath(p).parent.parent == pages_dir):
        visuals_dir = PurePosixPath(page_path).parent / files["visuals_folder"]
        held = sorted(v for v in stored if PurePosixPath(v).name == files["visual"] and PurePosixPath(v).parent.parent == visuals_dir)
        pages.append((_loaded(stored[page_path]), [_loaded(stored[v]) for v in held]))
    return listing, pages


def report_pages(report_dir: Path) -> list[tuple[dict, list[dict]]]:
    return report_contents(report_dir)[1]


def _loaded(data: bytes):
    return json.loads(data.decode(textfiles.READ_ENCODING))


def _visuals(report_dir: Path):
    names = _names()
    container, config_keys = names["visual"]["visual"], names["visual_config"]
    for page, visuals in report_pages(report_dir):
        page_filters = _filters(page)
        for visual in visuals:
            state = visual[container].get(config_keys["query"], {}).get(names["visual_query"]["query_state"])
            if not state or visual[container][config_keys["visual_type"]] == names["visual_types"]["slicer"]:
                continue
            described, columns, measures = _describe(page[names["page"]["display_name"]], visual, state)
            yield described, columns, measures, page_filters + _filters(visual)


def _describe(page: str, visual: dict, state: dict) -> tuple[Visual, list[str], list[str]]:
    names = _names()
    query, container = names["query"], names["visual"]["visual"]
    refs = [_ref(p[names["projection"]["field"]]) for role in state.values() for p in role[names["visual_query"]["projections"]]]
    columns = [ref for kind, _, ref in refs if kind == query["column"]]
    measures = [(prop, ref) for kind, prop, ref in refs if kind == query["measure"]]
    described = Visual(
        page=page,
        type=visual[container][names["visual_config"]["visual_type"]],
        title=_title(visual[container]),
        name=visual[names["visual"]["name"]],
        fields=tuple(prop for _, prop, _ in refs),
        measures=tuple(prop for prop, _ in measures),
    )
    return described, columns, [ref for _, ref in measures]


def _named(measures: list[str]) -> list[str]:
    forms = _forms()
    return [forms["named"].format(alias=forms["alias"].format(index=i), measure=m) for i, m in enumerate(measures)]


def _query(columns: list[str], measures: list[str], filters: list[str]) -> str:
    if columns:
        forms, separator = _forms(), config.data(*datafiles.LANGUAGES_DAX)["syntax"]["list_separator"]
        return forms["top"].format(rows=forms["top_rows"], arguments=separator.join(columns + filters + _named(measures)))
    return _row(measures, filters)


def _row(measures: list[str], filters: list[str]) -> str:
    forms, separator = _forms(), config.data(*datafiles.LANGUAGES_DAX)["syntax"]["list_separator"]
    return forms["row"].format(measures=separator.join(_named(measures)), filters="".join(separator + f for f in filters))


def _ref(fx: dict) -> tuple[str, str, str]:
    query = _names()["query"]
    kind = query["column"] if query["column"] in fx else query["measure"]
    entity, prop = fx[kind][query["expression"]][query["source_ref"]][query["entity"]], fx[kind][query["property"]]
    return kind, prop, dax.column(entity, prop) if kind == query["column"] else config.data(*datafiles.LANGUAGES_DAX)["references"]["measure"].format(name=prop)


def _title(visual: dict) -> str | None:
    names = _names()
    query = names["query"]
    titles = visual.get(names["visual_config"]["container_objects"], {}).get(names["objects"]["title"]) or [{}]
    literal = (
        titles[0]
        .get(names["objects"]["properties"], {})
        .get(names["properties"]["text"], {})
        .get(query["expr"], {})
        .get(query["literal"], {})
        .get(query["value"])
    )
    return _unquote(literal) if literal else None


def _filters(container: dict) -> list[str]:
    names, forms = _names(), _forms()
    query, keys, held = names["query"], names["filter"], names["filter_config"]
    out = []
    for f in container.get(held["property"], {}).get(held["filters"], []):
        if keys["filter"] not in f or f.get(keys["type"]) in (names["filter_values"]["top_n"], names["filter_values"]["advanced"]):
            continue
        condition = f[keys["filter"]][query["where"]][0][query["condition"]]
        negate = query["not"] in condition
        condition = condition[query["not"]][query["expression"]] if negate else condition
        column = f[keys["field"]][query["column"]]
        ref = dax.column(column[query["expression"]][query["source_ref"]][query["entity"]], column[query["property"]])
        values = config.data(*datafiles.LANGUAGES_DAX)["syntax"]["list_separator"].join(
            _value(v[0][query["literal"]][query["value"]]) for v in condition[query["in"]][query["values"]]
        )
        out.append(forms["keep_filter"].format(column=ref, negation=forms["negation"] if negate else "", values=values))
    return out


def _value(literal: str) -> str:
    literals = _names()["literals"]
    if literal in (literals["true_value"], literals["false_value"]):
        return _forms()["boolean"].format(value=literal.upper())
    suffixes = tuple(literals[name].format(value="") for name in ("integer", "number"))
    number = next((literal.removesuffix(suffix) for suffix in suffixes if literal.endswith(suffix)), None)
    if number is not None and number.replace(literals["decimal_point"], "", 1).lstrip(literals["minus"]).isdigit():
        return number
    return dax.string(_unquote(literal))


def _unquote(literal: str) -> str:
    literals = _names()["literals"]
    return literal.strip(literals["quote"]).replace(literals["quote_escaped"], literals["quote"])
