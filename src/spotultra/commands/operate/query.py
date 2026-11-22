import re

from ... import config
from ...core import dax
from ...core.catalog.layout import NAMING_KINDS
from ...core.discovery import models as discovery_models
from ...core.project import Project
from ...errors import ServiceError, SpotUltraError
from ...exchange import instructions, layout, requests, runs
from ..shared import publish, session, target

_SCALAR_START = re.compile(
    r"^\s*(?:\[|[-+]?\d|\"|(?:COUNTROWS|COUNT|COUNTA|COUNTX|COUNTBLANK|DISTINCTCOUNT|SUM|SUMX|AVERAGE|AVERAGEX|MIN|MINX|MAX|MAXX|CALCULATE|DIVIDE|IF|SWITCH"
    r"|FORMAT|DATEDIFF|LOOKUPVALUE|ISBLANK|SELECTEDVALUE|HASONEVALUE|CONCATENATEX|COALESCE|RANKX|NOW|TODAY|UTCNOW|YEAR|MONTH|DAY|DATE|VALUE|LEN|ROUND"
    r"|ABS|MEDIAN|MEDIANX|PERCENTILE\.INC|PERCENTILE\.EXC|FIRSTNONBLANK|LASTNONBLANK|MAXA|MINA|BLANK|TRUE|FALSE|NOT|AND|OR|INT|CONTAINSSTRING)\s*\()",
    re.I,
)
_INFO_FAMILY = "INFO."
DISCOVERY_KIND = NAMING_KINDS[2]
MESSAGES = ("messages", "operate.yaml")


def run(project: Project, work: target.Work, text: str, model: str | None = None) -> list[dict]:
    head = dax.skip_comments(text)
    if head.upper().startswith(("EVALUATE", "DEFINE")):
        wrapped = text
    elif _SCALAR_START.match(head):
        wrapped = f"EVALUATE {{ {text}\n}}"
    else:
        wrapped = f"EVALUATE {text}\n"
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
    return any(kind == "word" and word.upper().startswith(_INFO_FAMILY) for kind, _, word in dax.tokens(text))


def _texts() -> dict:
    return config.data(*MESSAGES)["query"]


def cell(value) -> str:
    escapes = _texts()["escapes"]
    return "" if value is None else "".join(escapes.get(ch, ch) for ch in str(value))


def _table_names(project: Project, work: target.Work, found: target.ModelTarget, model: str | None, discovery: bool) -> list[str]:
    if discovery:
        return list(discovery_models.PROFILE_TABLES)
    if project.report_only:
        return target.table_names(work.shape(found)[0]) if model is None else []
    try:
        spec_model = publish.load_model(project)[0]
    except SpotUltraError:
        return []
    return [t.name for t in spec_model.tables] if found.own == publish.MODEL_KIND else []


def table(rows: list[dict], args) -> str:
    texts, shown = _texts(), getattr(args, instructions.dest("max_rows"))
    if not rows:
        return texts["no_rows"]
    columns = list(rows[0])
    joined = texts["cell_separator"]
    out = [joined.join(cell(c) for c in columns)] + [joined.join(cell(r[c]) for c in columns) for r in rows[:shown]]
    return config.listed(out + ([texts["more_rows"].format(count=len(rows) - shown)] if len(rows) > shown else []))


def register(command) -> None:
    names = layout.names()
    c = command("query", model=True, text=table, exchange=True)
    c.arg(names["arguments"]["dax"])
    c.arg(instructions.option("max_rows"), type=int, default=names["limits"]["query_rows"])


def invoke(args):
    project = session.open_project(args.project)
    return run(project, target.Work(session.project_run(project, args), project.report_only), getattr(args, layout.names()["arguments"]["dax"]), args.model)
