from ... import config, datafiles, textfiles
from ...core import check_rules
from ...core.project import Project
from ...exchange import layout
from ..shared import target
from ..shared.publish.loading import model_for_report
from ..shared.session import command_run, opening
from . import guide

COMMAND = "dictionary"


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["dictionary"]


def run(project: Project, work: target.Work) -> dict:
    texts, keys = _texts(), layout.names()["result"]
    model, found, _ = model_for_report(project, work)
    formats = found is None
    lines = [texts["title"].format(name=model.name), "", texts["intro"], ""]
    for t in model.tables:
        if t.hidden and not any(not m.hidden for m in t.measures):
            continue
        visible = [c for c in t.columns if not c.hidden]
        if not t.hidden and visible:
            lines += [texts["table"].format(name=t.name) + (texts["table_about"].format(about=t.desc) if t.desc else ""), "", texts["columns"]]
            lines += [texts["column"].format(name=c.name, type=c.type, about=c.desc or "") for c in visible] + [""]
    measures = [(t.name, m) for t in model.tables for m in t.measures if not m.hidden]
    if measures and formats:
        lines += [texts["measures"], "", texts["formatted_measures"]]
        lines += [texts["formatted_measure"].format(name=m.name, format=m.format or "", folder=m.folder or "", about=m.desc or "") for _, m in measures] + [""]
    elif measures:
        lines += [texts["measures"], "", texts["plain_measures"]]
        lines += [texts["plain_measure"].format(name=m.name, folder=m.folder or "", about=m.desc or "") for _, m in measures] + [""]
    if model.relationships:
        lines += [texts["relationships"], ""]
        lines += [
            texts["relationship"].format(
                from_table=r.from_table, from_column=r.from_column, to_table=r.to_table, to_column=r.to_column, inactive="" if r.active else texts["inactive"]
            )
            for r in model.relationships
        ] + [""]
    text = "\n".join(lines)
    path = project.path(layout.names()["project_paths"]["dictionary"])
    textfiles.write(path, text)
    return {
        keys["dictionary"]: str(path),
        keys["tables"]: sum(1 for t in model.tables if not t.hidden and any(not c.hidden for c in t.columns)),
        keys["measures"]: len(measures),
        keys["chars"]: len(text),
        keys["rules"]: guide.rules_section(check_rules.printed_by(COMMAND), project),
    }


def register(command) -> None:
    command(COMMAND, exchange=True)


def invoke(args):
    project = opening.open_project(args.project)
    return run(project, target.Work(command_run.project_run(project, args), project.report_only))
