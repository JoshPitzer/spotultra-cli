import json
import time
from dataclasses import asdict

from ...core import checks as checks_spec
from ...core import dax, settings
from ...core.project import BUILD_DIR, CHECKS_FILE, WORK_DIR, Project
from ...core.report import query as report_query
from ...errors import ServiceError
from ...service import powerbi
from ..shared import session, target
from ..shared.publish import load_model

VERIFY_FILE = "verify.json"
NOT_QUERIED = "slicers, titles, banners and text boxes have no data query, so `report.visuals` (built) exceeds `queried`"
EMPTY_MEANS = "no rows or BLANK under the page and visual filters; not a failure, confirm each is empty for a data reason and say so"
_CHUNK = 12
SLOW_MEANS = "the service took this long to answer the visual, so readers wait as long: use fewer columns from fewer tables, or a measure, and ship again"


def run(project: Project, include_report: bool = True, full: bool = False, parts: tuple[str, ...] = ("columns", "measures", "checks", "visuals")) -> dict:
    if project.report_only:
        found = target.resolve(project)
        parts = tuple(p for p in parts if p == "visuals")
        model = None
    else:
        model, _ = load_model(project)
        found = target.resolve(project, model.name)
    workspace, model_id = found.workspace_id, found.model_id
    sent = []

    def execute(query: str) -> list[dict]:
        sent.append(query)
        return powerbi.execute_dax(workspace, model_id, query)

    names = list(model.measures()) if model else []
    result = {"model": found.model_name, "measures": len(names)}
    if "columns" in parts:
        result["column_errors"] = _column_errors(execute, [(t.name, c.name) for t in model.tables for c in t.columns if c.expr])
    if "measures" in parts:
        result["measure_errors"] = _measure_errors(execute, names)
    if "checks" in parts and project.path(CHECKS_FILE).exists():
        tables = [t.name for t in model.tables]
        loaded = [{**c, **({"dax": dax.quote_tables(str(c["dax"]), tables)} if "dax" in c else {})} for c in checks_spec.load(project.path(CHECKS_FILE))]
        types = {(t.name.lower(), c.name.lower()): c.type for t in model.tables for c in t.columns}
        result["checks"] = _checks(execute, loaded, types)
    report_dir = next(project.path(BUILD_DIR).glob("*.Report"), None) if include_report and "visuals" in parts else None
    if report_dir:
        result["visuals"] = _visuals(
            execute, report_dir, float(settings.rules(project.dir, project.requirement, project.report_template)["verify"]["slow_seconds"])
        )
    result["queries"] = len(sent)
    details = save(project, result)
    return result if full else summary(result, str(details))


def save(project: Project, result: dict):
    details = project.path(WORK_DIR) / VERIFY_FILE
    details.parent.mkdir(parents=True, exist_ok=True)
    details.write_text(json.dumps(result, indent=1, default=str))
    return details


def merge(first: dict, second: dict) -> dict:
    return {**first, **second, "queries": first.get("queries", 0) + second.get("queries", 0)}


def summary(result: dict, details: str) -> dict:
    out = {"model": result["model"], "measures": result["measures"], "measure_errors": result.get("measure_errors", {})}
    out |= {"column_errors": result.get("column_errors", {}), "queries": result["queries"]}
    if "checks" in result:
        failed = [c for c in result["checks"] if c["status"] != "pass"]
        out["checks"] = {"passed": len(result["checks"]) - len(failed), "failed": failed}
    if "visuals" in result:
        visuals = result["visuals"]
        out["visuals"] = {"ok": visuals["ok"], "empty": [_label(e) for e in visuals["empty"]], "errors": [_label(e) for e in visuals["errors"]]}
        out["visuals"]["queried"] = visuals["ok"] + len(visuals["empty"]) + len(visuals["errors"])
        out["visuals"]["not_queried"] = NOT_QUERIED
        if visuals["empty"]:
            out["visuals"]["empty_means"] = EMPTY_MEANS
        if visuals.get("slow"):
            out["visuals"]["slow"] = [_label(e) for e in visuals["slow"]]
            out["visuals"]["slow_means"] = SLOW_MEANS
    out["details"] = details
    return out


def _measure_errors(execute, names: list[str]) -> dict:
    errors = {}
    for i in range(0, len(names), _CHUNK):
        chunk = names[i : i + _CHUNK]
        try:
            execute("EVALUATE ROW(" + ", ".join(f"{_name(n)}, {_ref(n)}" for n in chunk) + ")")
        except ServiceError:
            for n in chunk:
                try:
                    execute(f"EVALUATE ROW({_name(n)}, {_ref(n)})")
                except ServiceError as e:
                    errors[n] = str(e)[:300]
    return errors


def _column_errors(execute, columns: list[tuple[str, str]]) -> dict:
    errors = {}
    for i in range(0, len(columns), _CHUNK):
        chunk = columns[i : i + _CHUNK]
        try:
            execute("EVALUATE ROW(" + ", ".join(f'"c{j}", {_probe(t, c)}' for j, (t, c) in enumerate(chunk)) + ")")
        except ServiceError:
            for t, c in chunk:
                try:
                    execute(f'EVALUATE ROW("v", {_probe(t, c)})')
                except ServiceError as e:
                    errors[f"{t}[{c}]"] = str(e)[:300]
    return errors


def _probe(table: str, column: str) -> str:
    return f"COUNTROWS(FILTER(VALUES({dax.column(table, column)}), TRUE()))"


def _checks(execute, checks: list[dict], types: dict | None = None) -> list[dict]:
    results = []
    scalar = [c for c in checks if checks_spec.kind(c) == "scalar"]
    shaped = {id(c): _shaped(execute, c, types) for c in checks if checks_spec.kind(c) != "scalar"}
    for i in range(0, len(scalar), _CHUNK):
        chunk = scalar[i : i + _CHUNK]
        try:
            row = (execute("EVALUATE ROW(" + ", ".join(f'"c{j}", {c["dax"]}\n' for j, c in enumerate(chunk)) + ")") or [{}])[0]
        except ServiceError:
            results += [_check(execute, c) for c in chunk]
            continue
        results += [checks_spec.evaluate(c, row.get(f"c{j}")) for j, c in enumerate(chunk)]
    by_id = {id(c): r for c, r in zip(scalar, results, strict=True)} | shaped
    return [{**by_id[id(c)], "source": c.get("source")} for c in checks]


def _shaped(execute, check: dict, types: dict | None) -> dict:
    try:
        rows = execute(checks_spec.query(check, types))
    except ServiceError as e:
        return {"name": check["name"], "status": "error", "detail": str(e)[:300]}
    return checks_spec.evaluate_rows(check, rows)


def _name(measure: str) -> str:
    return '"' + measure.replace('"', '""') + '"'


def _ref(measure: str) -> str:
    return "[" + measure.replace("]", "]]") + "]"


def _check(execute, check: dict) -> dict:
    try:
        got = execute(f'EVALUATE ROW("v", {check["dax"]}\n)')[0]["v"]
    except ServiceError as e:
        return {"name": check["name"], "status": "error", "detail": str(e)[:300]}
    return checks_spec.evaluate(check, got)


def _visuals(execute, report_dir, slow: float) -> dict:
    result = {"ok": 0, "empty": [], "errors": [], "slow": []}
    for unit in report_query.grouped_queries(report_dir):
        started = time.monotonic()
        try:
            rows = execute(unit["query"])
        except ServiceError as e:
            if len(unit["visuals"]) == 1:
                result["errors"].append(_entry(unit["visuals"][0]["visual"], str(e)))
                continue
            for v in unit["visuals"]:
                _tally(result, v["visual"], _attempt(execute, v["query"], result, v["visual"]))
            continue
        _slow(result, unit, time.monotonic() - started, slow)
        for v in unit["visuals"]:
            if v["aliases"] is None:
                _tally(result, v["visual"], rows)
            else:
                _tally(result, v["visual"], [{a: (rows[0] if rows else {}).get(a) for a in v["aliases"]}])
    return result


def _slow(result: dict, unit: dict, seconds: float, limit: float) -> None:
    if seconds >= limit:
        for v in unit["visuals"]:
            result["slow"].append(_entry(v["visual"], f"{seconds:.0f} s"))


def _attempt(execute, query: str, result: dict, visual: report_query.Visual) -> list[dict] | None:
    try:
        return execute(query)
    except ServiceError as e:
        result["errors"].append(_entry(visual, str(e)))
        return None


def _tally(result: dict, visual: report_query.Visual, rows: list[dict] | None) -> None:
    if rows is None:
        return
    if any(v is not None for r in rows for v in r.values()):
        result["ok"] += 1
    else:
        result["empty"].append(_entry(visual, "BLANK" if visual.fields == visual.measures else "no rows"))


def _entry(visual: report_query.Visual, detail: str) -> dict:
    return {**asdict(visual), "detail": detail[:300]}


def _label(entry: dict) -> str:
    title = f' "{entry["title"]}"' if entry["title"] else ""
    return f"{entry['page']} / {entry['type']}{title} [{', '.join(entry['fields'])}]: {entry['detail']}"


def register(command) -> None:
    c = command("verify")
    c.arg("--no-report", action="store_true")


def invoke(args):
    return run(session.open_project(args.project), not args.no_report, args.json)
