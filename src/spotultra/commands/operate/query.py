import re

from ...core import dax, naming
from ...core.discovery import models as discovery_models
from ...core.project import Project
from ...errors import ServiceError, SpotUltraError
from ...service import powerbi
from ..shared import publish, session, target

_SCALAR_START = re.compile(
    r"^\s*(?:\[|[-+]?\d|\"|(?:COUNTROWS|COUNT|COUNTA|COUNTX|COUNTBLANK|DISTINCTCOUNT|SUM|SUMX|AVERAGE|AVERAGEX|MIN|MINX|MAX|MAXX|CALCULATE|DIVIDE|IF|SWITCH"
    r"|FORMAT|DATEDIFF|LOOKUPVALUE|ISBLANK|SELECTEDVALUE|HASONEVALUE|CONCATENATEX|COALESCE|RANKX|NOW|TODAY|UTCNOW|YEAR|MONTH|DAY|DATE|VALUE|LEN|ROUND"
    r"|ABS|MEDIAN|MEDIANX|PERCENTILE\.INC|PERCENTILE\.EXC|FIRSTNONBLANK|LASTNONBLANK|MAXA|MINA|BLANK|TRUE|FALSE|NOT|AND|OR|INT|CONTAINSSTRING)\s*\()",
    re.I,
)
_INFO_FAMILY = "INFO."
TEXT_ESCAPES = {"\\": "\\\\", "\t": "\\t", "\n": "\\n", "\r": "\\r"}


def run(project: Project, text: str, model: str | None = None) -> list[dict]:
    head = dax.skip_comments(text)
    if head.upper().startswith(("EVALUATE", "DEFINE")):
        wrapped = text
    elif _SCALAR_START.match(head):
        wrapped = f"EVALUATE {{ {text}\n}}"
    else:
        wrapped = f"EVALUATE {text}\n"
    try:
        return powerbi.execute_dax(*publish.deployed(project, model), dax.quote_tables(wrapped, _table_names(project, model)))
    except ServiceError as e:
        if model == naming.item("discovery", project.dir, project.name, project.requirement):
            raise ServiceError(
                f"{e}\nthe Discovery model holds only the profile tables ({', '.join(discovery_models.PROFILE_TABLES)}), not the source tables; "
                "read profile.md, or query the source tables after `ship --until model` against the model itself"
            ) from None
        if _uses_info(text):
            raise ServiceError(
                f"INFO functions are not available on this model; use `spotultra inspect`, or SUMMARIZECOLUMNS over the table, instead\n{e}"
            ) from None
        if wrapped is text:
            raise
        raise ServiceError(
            f'{e}\nwrapped as: {wrapped.strip()}\nfor a scalar use ROW("v", <expr>) or {{ <expr> }}; for a table pass the table expression'
        ) from None


def _uses_info(text: str) -> bool:
    return any(kind == "word" and word.upper().startswith(_INFO_FAMILY) for kind, _, word in dax.tokens(text))


def cell(value) -> str:
    return "" if value is None else "".join(TEXT_ESCAPES.get(ch, ch) for ch in str(value))


def _table_names(project: Project, model: str | None) -> list[str]:
    if model == naming.item("discovery", project.dir, project.name, project.requirement):
        return list(discovery_models.PROFILE_TABLES)
    if project.report_only:
        return target.read_table_names(target.resolve(project)) if model is None else []
    try:
        spec_model = publish.load_model(project)[0]
    except SpotUltraError:
        return []
    return [t.name for t in spec_model.tables] if model in (None, spec_model.name) else []


def table(rows: list[dict], args) -> str:
    if not rows:
        return "(no rows)"
    columns = list(rows[0])
    out = ["\t".join(cell(c) for c in columns)] + ["\t".join(cell(r[c]) for c in columns) for r in rows[: args.max_rows]]
    return "\n".join(out + ([f"... {len(rows) - args.max_rows} more rows"] if len(rows) > args.max_rows else []))


def register(command) -> None:
    c = command("query", model=True, text=table)
    c.arg("dax")
    c.arg("--max-rows", type=int, default=50)


def invoke(args):
    return run(session.open_project(args.project), args.dax, args.model)
