import re
from collections import Counter

from . import model as model_reader
from . import report as report_reader

DAX_LINES = 30
M_LINES = 12
TITLE_CHARS = 80
INLINE_CHARS = 200
LINE_CHARS = 300
LITERAL_CHARS = 160
SUFFIXES = (".tmdl", ".json", ".pbir", ".pbism")
SKIPPED = ("StaticResources", "cultures")
TRANSFORMS = ("Table.", "List.", "Text.", "Record.", "Number.", "Date.", "DateTime.", "Value.", "Splitter.", "Combiner.", "Replacer.")
_VISUAL_ID = re.compile(r"(?:[0-9A-F]{32}|\d{10,})$")
_LONG_LITERAL = re.compile(rf'"([^"\n]{{{LITERAL_CHARS},}})"')


def relevant(path: str) -> bool:
    return path.endswith(SUFFIXES) and not any(part in SKIPPED for part in path.split("/"))


def summarize(name: str, model_files: dict[str, str], report_files: dict[str, str], header: dict | None = None) -> tuple[str, dict]:
    model = model_reader.read(model_files)
    report = report_reader.read(report_files)
    visuals = report.visuals()
    stats = {
        "tables": len(model.tables),
        "measures": len(model.measures()),
        "relationships": len(model.relationships),
        "pages": len(report.pages),
        "visuals": len(visuals),
        "data_visuals": sum(1 for v in visuals if v.fields),
    }
    lines = [f"# {name}", ""]
    lines += [f"{k.replace('_', ' ').capitalize()}: {v}" for k, v in (header or {}).items() if v]
    lines += [
        f"Model: {stats['tables']} tables, {stats['measures']} measures, {stats['relationships']} relationships"
        + (f", {len(model.functions)} functions" if model.functions else "")
        + (f", {model.auto_dates} auto date tables omitted" if model.auto_dates else ""),
        f"Report: {stats['pages']} pages, {stats['visuals']} visuals ({stats['data_visuals']} bound to data), {len(report.bookmarks)} bookmarks",
        "",
        *_model(model),
        *_report(report),
    ]
    text = "\n".join(lines).rstrip("\n") + "\n"
    return text, {**stats, "chars": len(text)}


def index(rows: list[dict]) -> str:
    columns = ("conversion", "source", "report_format", "pages", "data_visuals", "tables", "measures", "relationships")
    lines = ["# Conversions", "", "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for row in rows:
        cells = [f"[{row['conversion']}]({row['conversion']}/summary.md)", *(str(row.get(c, "")) for c in columns[1:])]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def _model(model: model_reader.Model) -> list[str]:
    lines = ["## Model", "", "### Tables", "", "| table | kind | columns | measures | source |", "|---|---|---|---|---|"]
    for t in model.tables:
        lines.append(f"| {t.name}{' (hidden)' if t.hidden else ''} | {t.kind} | {len(t.columns)} | {len(t.measures)} | {_sources(t.source)} |")
    lines.append("")
    if model.relationships:
        lines += ["### Relationships", ""]
        lines += [_relationship(r) for r in model.relationships]
        lines.append("")
    lines += ["### Columns", ""]
    for t in model.tables:
        if not t.columns:
            continue
        plain = [f"{c.name}{'°' if c.hidden else ''} {c.type}" for c in t.columns if not c.expr]
        lines.append(f"- **{t.name}**: " + ", ".join(plain) if plain else f"- **{t.name}**")
        for c in (c for c in t.columns if c.expr):
            lines += _definition(f"  - {c.name}{'°' if c.hidden else ''}", c.expr, t.file, "    ")
        lines += [f"  - hierarchy {h}" for h in t.hierarchies]
        for item, expr in t.items:
            lines += _definition(f"  - item {item}", expr, t.file, "    ")
    lines += ["", "° hidden", ""]
    measured = [t for t in model.tables if t.measures]
    if measured:
        lines += ["### Measures", ""]
        for t in measured:
            lines += [f"#### {t.name}", ""]
            for m in t.measures:
                lines += _measure(m, t.file)
            lines.append("")
    queries = [(t.name, t.source) for t in model.tables if t.source and t.kind not in ("calculated", "field parameter")]
    if queries or model.expressions:
        lines += ["### Power Query", ""]
        for name, source in [*model.expressions, *queries]:
            lines += [f"- {name}", *_block(source, "m", M_LINES, "  ")]
        lines.append("")
    calculated = [(t.name, t.source) for t in model.tables if t.kind in ("calculated", "field parameter") and t.source]
    if calculated:
        lines += ["### Calculated tables", ""]
        for name, source in calculated:
            lines += [f"- {name}", *_block(source, "dax", DAX_LINES, "  ")]
        lines.append("")
    if model.functions:
        lines += ["### Functions", ""]
        for name, expr, desc in model.functions:
            lines += [f"- {name}" + (f": {desc}" if desc else ""), *_block(expr, "dax", DAX_LINES, "  ")]
        lines.append("")
    if model.roles:
        lines += ["### Roles", ""]
        lines += [f"- {name}: " + "; ".join(f"{t} = {_inline(f)}" for t, f in permissions) for name, permissions in model.roles]
        lines.append("")
    return lines


def _relationship(r: model_reader.Relationship) -> str:
    return f"- {r.source} {r.cardinality} {r.target}" + (" both directions" if r.both else "") + ("" if r.active else " inactive")


def _measure(m: model_reader.Measure, file: str) -> list[str]:
    tags = [m.format and f"format {m.format}", m.dynamic_format and "dynamic format", m.folder and f"folder {m.folder}", m.hidden and "hidden"]
    tags = [t for t in tags if t]
    head = f"- **{m.name}**" + (f" ({', '.join(tags)})" if tags else "") + (f": {m.desc}" if m.desc else "")
    return _definition(head, m.expr, file, "  ")


def _definition(head: str, expr: str, where: str, pad: str) -> list[str]:
    if "\n" not in expr.strip() and len(_compact(expr)) <= INLINE_CHARS:
        return [f"{head} = {_inline(expr)}"]
    return [head, *_block(expr, "dax", DAX_LINES, pad, where)]


def _report(report: report_reader.Report) -> list[str]:
    lines = ["## Report", ""]
    facts = [
        ("Themes", ", ".join(report.themes)),
        ("Custom visuals", ", ".join(report.custom_visuals)),
        ("Images", report.images or ""),
        ("Report filters", ", ".join(report.filters)),
        ("Bookmarks", ", ".join(report.bookmarks)),
    ]
    lines += [f"- {k}: {v}" for k, v in facts if v]
    lines.append("")
    for number, page in enumerate(report.pages, 1):
        tags = [t for t in (page.kind, page.hidden and "hidden") if t]
        lines += [f"### {number}. {page.name} ({page.width:g}x{page.height:g}{', ' + ', '.join(tags) if tags else ''})", ""]
        if page.filters:
            lines += [f"Filters: {', '.join(page.filters)}", ""]
        for v in (v for v in page.visuals if v.fields):
            roles = "; ".join(f"{role}={', '.join(fields)}" for role, fields in v.fields.items())
            title = f' "{v.title[:TITLE_CHARS]}"' if v.title else ""
            lines.append(f"- {_visual_type(v.type)}{title}{' (hidden)' if v.hidden else ''}: {roles}")
        other = Counter(_visual_type(v.type) for v in page.visuals if not v.fields)
        if other:
            lines.append("- other: " + ", ".join(f"{count} {kind}" for kind, count in other.most_common()))
        lines.append("")
    return lines


def _visual_type(kind: str) -> str:
    return _VISUAL_ID.sub("", kind) or kind


def _sources(source: str) -> str:
    if "Binary.Decompress(Binary.FromText(" in source:
        return "entered data"
    found = list(dict.fromkeys(re.findall(r"\b((?:[A-Z][A-Za-z]*\.)+[A-Z][A-Za-z]*)\s*\(", source)))
    calls = [f for f in found if not f.startswith(TRANSFORMS)]
    if calls:
        return ", ".join(calls[:4])
    return "derived" if re.search(r"\blet\b", source) else "DAX" if source.strip() else ""


def _compact(expr: str) -> str:
    return _LONG_LITERAL.sub(lambda m: f'"{m.group(1)[:40]}...({len(m.group(1))} chars)"', expr)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit]}... ({len(text)} chars)"


def _inline(expr: str | None) -> str:
    return "`" + _clip(re.sub(r"\s+", " ", _compact(expr or "").strip()).replace("`", "'"), INLINE_CHARS) + "`"


def _block(expr: str, language: str, limit: int, pad: str, where: str = "") -> list[str]:
    body = re.sub(r"\n\s*\n(\s*\n)+", "\n\n", _compact(expr)).strip("\n").split("\n")
    shown = [_clip(line, LINE_CHARS) for line in body[:limit]]
    more = [f"{pad}... {len(body) - limit} more lines" + (f" in {where}" if where else "")] if len(body) > limit else []
    return [f"{pad}```{language}", *(pad + line for line in shown), f"{pad}```", *more]
