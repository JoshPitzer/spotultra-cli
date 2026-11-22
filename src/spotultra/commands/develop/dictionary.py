from ...core.project import Project
from ..shared import session, target
from ..shared.publish import model_for_report

DICTIONARY_FILE = "dictionary.md"


def run(project: Project, work: target.Work) -> dict:
    model, found, _ = model_for_report(project, work)
    formats = found is None
    lines = [
        f"# Model dictionary: {model.name}",
        "",
        "Visible tables, columns and measures with their descriptions, for report authoring. Hidden objects and expressions are omitted.",
        "",
    ]
    for t in model.tables:
        if t.hidden and not any(not m.hidden for m in t.measures):
            continue
        visible = [c for c in t.columns if not c.hidden]
        if not t.hidden and visible:
            lines += [f"## {t.name}" + (f": {t.desc}" if t.desc else ""), "", "| column | type | description |", "|---|---|---|"]
            lines += [f"| {c.name} | {c.type} | {c.desc or ''} |" for c in visible] + [""]
    measures = [(t.name, m) for t in model.tables for m in t.measures if not m.hidden]
    if measures and formats:
        lines += ["## Measures", "", "| measure | format | folder | description |", "|---|---|---|---|"]
        lines += [f"| {m.name} | {m.format or ''} | {m.folder or ''} | {m.desc or ''} |" for _, m in measures] + [""]
    elif measures:
        lines += ["## Measures", "", "| measure | folder | description |", "|---|---|---|"]
        lines += [f"| {m.name} | {m.folder or ''} | {m.desc or ''} |" for _, m in measures] + [""]
    if model.relationships:
        lines += ["## Relationships", ""]
        lines += [f"- {r.from_table}[{r.from_column}] -> {r.to_table}[{r.to_column}]" + ("" if r.active else " (inactive)") for r in model.relationships] + [""]
    text = "\n".join(lines)
    project.path(DICTIONARY_FILE).write_text(text)
    return {
        "dictionary": str(project.path(DICTIONARY_FILE)),
        "tables": sum(1 for t in model.tables if not t.hidden and any(not c.hidden for c in t.columns)),
        "measures": len(measures),
        "chars": len(text),
    }


def register(command) -> None:
    command("dictionary", exchange=True)


def invoke(args):
    project = session.open_project(args.project)
    return run(project, target.Work(session.project_run(project, args), project.report_only))
