import json
import re
from dataclasses import dataclass, field

AGGREGATIONS = {0: "Sum", 1: "Avg", 2: "Count", 3: "Min", 4: "Max", 5: "CountNonNull", 6: "Median", 7: "StdDev", 8: "Var"}
OPERATORS = {0: "+", 1: "-", 2: "*", 3: "/"}
LEGACY_PAGE_TYPES = {1: "Tooltip"}
IMAGE_TYPES = ("Image", 100)


@dataclass
class Visual:
    type: str
    title: str = ""
    fields: dict[str, list[str]] = field(default_factory=dict)
    hidden: bool = False


@dataclass
class Page:
    name: str
    width: float
    height: float
    kind: str = ""
    hidden: bool = False
    filters: list[str] = field(default_factory=list)
    visuals: list[Visual] = field(default_factory=list)


@dataclass
class Report:
    pages: list[Page] = field(default_factory=list)
    filters: list[str] = field(default_factory=list)
    bookmarks: list[str] = field(default_factory=list)
    themes: list[str] = field(default_factory=list)
    custom_visuals: list[str] = field(default_factory=list)
    images: int = 0

    def visuals(self) -> list[Visual]:
        return [v for p in self.pages for v in p.visuals]


def read(files: dict[str, str]) -> Report:
    return _legacy(files) if "report.json" in files else _pbir(files)


def field_text(expr: dict, aliases: dict[str, str] | None = None) -> str:
    aliases = aliases or {}
    if not isinstance(expr, dict):
        return "?"
    if "Column" in expr:
        return f"{_entity(expr['Column'].get('Expression'), aliases)}[{expr['Column'].get('Property')}]"
    if "Measure" in expr:
        return f"[{expr['Measure'].get('Property')}]"
    if "Aggregation" in expr:
        inner = expr["Aggregation"]
        return f"{AGGREGATIONS.get(inner.get('Function'), 'Agg')}({field_text(inner.get('Expression'), aliases)})"
    if "HierarchyLevel" in expr:
        level = expr["HierarchyLevel"]
        hierarchy = (level.get("Expression") or {}).get("Hierarchy") or {}
        base = hierarchy.get("Expression") or {}
        if "PropertyVariationSource" in base:
            variation = base["PropertyVariationSource"]
            return f"{_entity(variation.get('Expression'), aliases)}[{variation.get('Property')}].{level.get('Level')}"
        return f"{_entity(base, aliases)}[{hierarchy.get('Hierarchy')}].{level.get('Level')}"
    if "SparklineData" in expr:
        return f"Sparkline({field_text(expr['SparklineData'].get('Measure'), aliases)})"
    if "NativeVisualCalculation" in expr:
        return f"VisualCalc({expr['NativeVisualCalculation'].get('Name')})"
    if "GroupRef" in expr:
        return f"{_entity(expr['GroupRef'].get('Expression'), aliases)}[{expr['GroupRef'].get('Property')}]"
    if "Arithmetic" in expr:
        inner = expr["Arithmetic"]
        operator = OPERATORS.get(inner.get("Operator"), "?")
        return f"({field_text(inner.get('Left'), aliases)} {operator} {field_text(inner.get('Right'), aliases)})"
    if "Literal" in expr:
        return _literal(expr["Literal"].get("Value"))
    return next(iter(expr), "?")


def _entity(expr, aliases: dict[str, str]) -> str:
    source = (expr or {}).get("SourceRef") or {}
    return source.get("Entity") or aliases.get(source.get("Source"), source.get("Source") or "?")


def _literal(value) -> str:
    text = str(value or "")
    return text[1:-1].replace("''", "'") if len(text) > 1 and text[0] == text[-1] == "'" else text


def _title(objects: dict) -> str:
    try:
        return _literal(objects["title"][0]["properties"]["text"]["expr"]["Literal"]["Value"])
    except (KeyError, IndexError, TypeError):
        return ""


def _load(text: str | None, default):
    if not text:
        return default
    try:
        return json.loads(text)
    except ValueError:
        return default


def _filters(filters) -> list[str]:
    found = []
    for f in filters if isinstance(filters, list) else []:
        expr = f.get("field") or f.get("expression") if isinstance(f, dict) else None
        if expr:
            found.append(field_text(expr))
    return list(dict.fromkeys(found))


def _images(packages: list[dict]) -> int:
    return sum(1 for p in packages for item in p.get("items") or [] if p.get("name") == "RegisteredResources" and item.get("type") in IMAGE_TYPES)


def _themes(collection: dict) -> list[str]:
    return [collection[k]["name"] for k in ("baseTheme", "customTheme") if isinstance(collection.get(k), dict) and collection[k].get("name")]


def _pbir(files: dict[str, str]) -> Report:
    meta = _load(files.get("definition/report.json"), {})
    report = Report(
        filters=_filters((meta.get("filterConfig") or {}).get("filters")),
        themes=_themes(meta.get("themeCollection") or {}),
        custom_visuals=list(meta.get("publicCustomVisuals") or []),
        images=_images(meta.get("resourcePackages") or []),
    )
    order = (_load(files.get("definition/pages/pages.json"), {}) or {}).get("pageOrder") or []
    pages = {p.split("/")[2] for p in files if re.fullmatch(r"definition/pages/[^/]+/page\.json", p)}
    for page_id in [*[p for p in order if p in pages], *sorted(pages - set(order))]:
        page = _load(files[f"definition/pages/{page_id}/page.json"], {})
        kind = page.get("type") or (page.get("pageBinding") or {}).get("type") or ""
        entry = Page(
            page.get("displayName", page_id),
            page.get("width", 0),
            page.get("height", 0),
            "" if kind == "Default" else kind,
            page.get("visibility") == "HiddenInViewMode",
            _filters((page.get("filterConfig") or {}).get("filters")),
        )
        prefix = f"definition/pages/{page_id}/visuals/"
        for path in sorted(p for p in files if p.startswith(prefix) and p.endswith("/visual.json")):
            entry.visuals.append(_pbir_visual(_load(files[path], {})))
        report.pages.append(entry)
    bookmarks = sorted(p for p in files if p.startswith("definition/bookmarks/") and p.endswith(".bookmark.json"))
    report.bookmarks = [_load(files[p], {}).get("displayName", p.rsplit("/", 1)[-1]) for p in bookmarks]
    return report


def _pbir_visual(data: dict) -> Visual:
    if "visualGroup" in data:
        return Visual("group", (data["visualGroup"] or {}).get("displayName", ""), hidden=bool(data.get("isHidden")))
    visual = data.get("visual") or {}
    state = (visual.get("query") or {}).get("queryState") or {}
    fields = {role: [_projection(p) for p in (spec or {}).get("projections") or []] for role, spec in state.items()}
    title = _title(visual.get("visualContainerObjects") or {})
    return Visual(visual.get("visualType", "?"), title, {k: v for k, v in fields.items() if v}, bool(data.get("isHidden")))


def _projection(projection: dict) -> str:
    return field_text(projection["field"]) if projection.get("field") else projection.get("queryRef", "?")


def _legacy(files: dict[str, str]) -> Report:
    data = _load(files.get("report.json"), {})
    config = _load(data.get("config"), {})
    packages = [p.get("resourcePackage") or {} for p in data.get("resourcePackages") or []]
    report = Report(
        filters=_filters(_load(data.get("filters"), [])),
        themes=_themes(config.get("themeCollection") or {}),
        custom_visuals=list(data.get("publicCustomVisuals") or []),
        images=_images(packages),
        bookmarks=[n for b in config.get("bookmarks") or [] for n in _bookmark(b)],
    )
    for section in sorted(data.get("sections") or [], key=lambda s: s.get("ordinal", 0)):
        section_config = _load(section.get("config"), {})
        page = Page(
            section.get("displayName", ""),
            section.get("width", 0),
            section.get("height", 0),
            LEGACY_PAGE_TYPES.get(section_config.get("type"), ""),
            section_config.get("visibility") == 1,
            _filters(_load(section.get("filters"), [])),
        )
        page.visuals = [_legacy_visual(_load(c.get("config"), {})) for c in section.get("visualContainers") or []]
        report.pages.append(page)
    return report


def _bookmark(bookmark: dict) -> list[str]:
    children = bookmark.get("children") or []
    name = bookmark.get("displayName", "")
    return [f"{name}/{c.get('displayName', '')}" for c in children] if children else [name]


def _legacy_visual(config: dict) -> Visual:
    if "singleVisualGroup" in config:
        group = config["singleVisualGroup"] or {}
        return Visual("group", group.get("displayName", ""), hidden=bool(group.get("isHidden")))
    single = config.get("singleVisual") or {}
    query = single.get("prototypeQuery") or {}
    aliases = {f.get("Name"): f.get("Entity") for f in query.get("From") or []}
    named = {s.get("Name"): field_text(s, aliases) for s in query.get("Select") or [] if isinstance(s, dict)}
    fields = {role: [named.get(p.get("queryRef"), p.get("queryRef", "?")) for p in refs or []] for role, refs in (single.get("projections") or {}).items()}
    hidden = (single.get("display") or {}).get("mode") == "hidden"
    return Visual(single.get("visualType", "?"), _title(single.get("vcObjects") or {}), {k: v for k, v in fields.items() if v}, hidden)
