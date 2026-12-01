import re

from ... import config, datafiles
from ...core import dax
from ...core.catalog.layout import DISCOVERY_KIND, MODEL_KIND
from ...core.discovery import models as discovery_models
from ...core.project import Project
from ...errors import ServiceError, SpotUltraError
from ...exchange import instructions, layout, requests, runs
from ..shared import target
from ..shared.publish import loading
from ..shared.session import command_run, opening


def run(project: Project, work: target.Work, text: str, model: str | None = None) -> list[dict]:
    head = dax.skip_comments(text)
    forms = config.data(*datafiles.LANGUAGES_DAX)["query"]
    if head.upper().startswith(tuple(forms["statements"])):
        wrapped = text
    elif re.match(forms["scalar_start"], head, re.I):
        wrapped = forms["scalar"].format(text=text)
    else:
        wrapped = forms["table"].format(text=text)
    found = target.resolve(project, model)
    discovery = found.own == DISCOVERY_KIND
    queries = requests.Queries().folders("query")
    file = queries.named(
        "query", str(layout.names()["queries"]["query_file"]), dax.quote_tables(wrapped, _table_names(project, work, found, model, discovery)), text
    )
    [answer] = work.round([runs.Ask("queries", found.arguments(), request=queries.request(), own=found.own)])
    error = answer.query_error(file)
    if error is None:
        return answer.rows(file)
    if discovery:
        tables = config.listed(discovery_models.PROFILE_TABLES)
        raise ServiceError(instructions.text("query_discovery", error=error, tables=tables))
    if _uses_info(text):
        raise ServiceError(instructions.text("query_info", error=error))
    if wrapped is text:
        raise ServiceError(error)
    raise ServiceError(instructions.text("query_wrapped", error=error, wrapped=wrapped.strip()))


def _uses_info(text: str) -> bool:
    family = config.data(*datafiles.LANGUAGES_DAX)["query"]["info_family"]
    return any(kind == "word" and word.upper().startswith(family) for kind, _, word in dax.tokens(text))


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_OPERATE)["query"]


def cell(value) -> str:
    escapes = _texts()["escapes"]
    return "" if value is None else "".join(escapes.get(ch, ch) for ch in str(value))


def _table_names(project: Project, work: target.Work, found: target.ModelTarget, model: str | None, discovery: bool) -> list[str]:
    if discovery:
        return list(discovery_models.PROFILE_TABLES)
    if project.report_only:
        return target.table_names(work.shape(found)[0]) if model is None else []
    try:
        spec_model = loading.load_model(project)[0]
    except SpotUltraError:
        return []
    return [t.name for t in spec_model.tables] if found.own == MODEL_KIND else []


def table(rows: list[dict], args) -> str:
    texts = _texts()
    limit = getattr(args, instructions.dest("max_rows"))
    if not rows:
        return texts["no_rows"]
    shown = rows if limit is None else rows[:limit]
    columns = dict.fromkeys(key for row in (shown or rows[:1]) for key in row)
    joined = texts["cell_separator"]
    out = [joined.join(cell(c) for c in columns)]
    out.extend(joined.join(cell(row.get(c)) for c in columns) for row in shown)
    if len(shown) < len(rows):
        out.append(texts["more_rows"].format(count=len(rows) - len(shown)))
    return config.listed(out)


def register(command) -> None:
    names = layout.names()
    c = command("query", model=True, renderer=table, exchange=True)
    c.arg(names["arguments"]["dax"])
    c.arg(instructions.option("max_rows"), type=int)


def invoke(args):
    project = opening.open_project(args.project)
    return run(project, target.Work(command_run.project_run(project, args), project.report_only), getattr(args, layout.names()["arguments"]["dax"]), args.model)
