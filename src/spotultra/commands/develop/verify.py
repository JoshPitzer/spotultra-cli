import json
from dataclasses import asdict

from ... import config
from ...core import checks as checks_spec
from ...core import dax, settings
from ...core.project import BUILD_DIR, CHECKS_FILE, Project
from ...core.report import query as report_query
from ...exchange import instructions, layout, requests, runs
from ..shared import session, target
from ..shared.publish import load_model

VERIFY_FILE = "verify.json"
NOT_QUERIED = "slicers, titles, banners and text boxes have no data query, so `report.visuals` (built) exceeds `queried`"
EMPTY_MEANS = "no rows or BLANK under the page and visual filters; not a failure, confirm each is empty for a data reason and say so"
_CHUNK = 12
SLOW_MEANS = "the service took this long to answer the visual, so readers wait as long: use fewer columns from fewer tables, or a measure, and ship again"
PARTS = ("columns", "measures", "checks", "visuals")


def _check_keys() -> dict:
    return config.data("project", "spec-keys.yaml")["checks.yaml"]


def run(project: Project, work: target.Work, include_report: bool = True, full: bool = False, parts: tuple[str, ...] = PARTS) -> dict:
    if project.report_only:
        found = target.resolve(project)
        parts = tuple(p for p in parts if p == "visuals")
        model = None
    else:
        model, _ = load_model(project)
        found = target.resolve(project)
    queries = requests.Queries().folders(*parts)
    names = list(model.measures()) if model else []
    planned = {}
    if "columns" in parts:
        planned["columns"] = _chunked(queries, "columns", [(t.name, c.name) for t in model.tables for c in t.columns if c.expr], _columns, _column)
    if "measures" in parts:
        planned["measures"] = _chunked(queries, "measures", names, _measures, _measure)
    if "checks" in parts and project.path(CHECKS_FILE).exists():
        tables = [t.name for t in model.tables]
        loaded = [{**c, **({"dax": dax.quote_tables(str(c["dax"]), tables)} if "dax" in c else {})} for c in checks_spec.load(project.path(CHECKS_FILE))]
        types = {(t.name.lower(), c.name.lower()): c.type for t in model.tables for c in t.columns}
        planned["checks"] = _plan_checks(queries, loaded, types)
    report_dir = next(project.path(BUILD_DIR).glob("*.Report"), None) if include_report and "visuals" in parts else None
    if report_dir:
        planned["visuals"] = _plan_visuals(queries, report_dir)
    ask = [runs.Ask("queries", found.arguments(), request=queries.request(), own=found.own)] if queries.entries else []
    answers = work.labelled_round(found, ask) if project.report_only else (work.round(ask) if ask else [])
    answer = answers[0] if answers else None
    keys = layout.names()["verify"]
    result = {keys["model"]: (work.label or found.model_id) if project.report_only else model.name, keys["measures"]: len(names)}
    if "columns" in planned:
        result[keys["column_errors"]] = _errors(answer, planned["columns"])
    if "measures" in planned:
        result[keys["measure_errors"]] = _errors(answer, planned["measures"])
    if "checks" in planned:
        result[keys["checks"]] = _checks(answer, planned["checks"])
    if "visuals" in planned:
        result[keys["visuals"]] = _visuals(
            answer, planned["visuals"], float(settings.rules(project.dir, project.requirement, project.report_template)["verify"]["slow_seconds"])
        )
    result[keys["queries"]] = _sent(answer, queries)
    details = save(project, result)
    return result if full else summary(result, str(details))


def save(project: Project, result: dict):
    details = project.work / VERIFY_FILE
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


def _sent(answer, queries: requests.Queries) -> int:
    if answer is None:
        return 0
    return sum(1 + (len(spare) if answer.query_error(main) is not None else 0) for main, spare in queries.files)


def _chunked(queries: requests.Queries, place: str, members: list, whole, single) -> list:
    planned = []
    for i in range(0, len(members), _CHUNK):
        chunk = members[i : i + _CHUNK]
        main, spare = queries.add(place, whole(chunk), [_about(m) for m in chunk], [(single(m), _about(m)) for m in chunk])
        planned.append((chunk, main, spare))
    return planned


def _about(member) -> str:
    return dax.column(*member) if isinstance(member, tuple) else member


def _errors(answer, planned: list) -> dict:
    errors, names = {}, layout.names()
    for chunk, main, spare in planned:
        if answer.query_error(main) is None:
            continue
        for member, file in zip(chunk, spare, strict=True):
            error = answer.query_error(file)
            if error is not None:
                about = names["dax"]["member"].format(table=member[0], column=member[1]) if isinstance(member, tuple) else member
                errors[about] = error[: int(names["limits"]["error_chars"])]
    return errors


def _measures(chunk: list[str]) -> str:
    query = layout.names()["dax"]
    pairs = query["pair_separator"].join(query["measure_pair"].format(name=_name(n), reference=_ref(n)) for n in chunk)
    return query["row"].format(pairs=pairs)


def _measure(name: str) -> str:
    query = layout.names()["dax"]
    return query["row"].format(pairs=query["measure_pair"].format(name=_name(name), reference=_ref(name)))


def _columns(chunk: list[tuple[str, str]]) -> str:
    query = layout.names()["dax"]
    pairs = query["pair_separator"].join(
        query["named_pair"].format(alias=query["column_alias"].format(index=j), expression=_probe(t, c)) for j, (t, c) in enumerate(chunk)
    )
    return query["row"].format(pairs=pairs)


def _column(member: tuple[str, str]) -> str:
    query = layout.names()["dax"]
    return query["row"].format(pairs=query["named_pair"].format(alias=query["single_alias"], expression=_probe(*member)))


def _probe(table: str, column: str) -> str:
    return f"COUNTROWS(FILTER(VALUES({dax.column(table, column)}), TRUE()))"


def _plan_checks(queries: requests.Queries, checks: list[dict], types: dict | None) -> dict:
    scalar = [c for c in checks if checks_spec.kind(c) == "scalar"]
    shaped = [
        (c, queries.add("checks", checks_spec.query(c, types), c[_check_keys()["name"]])[0])
        for c in checks
        if checks_spec.kind(c) != _check_keys()["scalar_kind"]
    ]
    chunks, query = [], layout.names()["dax"]
    for i in range(0, len(scalar), _CHUNK):
        chunk = scalar[i : i + _CHUNK]
        pairs = query["pair_separator"].join(
            query["check_pair"].format(alias=query["column_alias"].format(index=j), expression=c[_check_keys()["dax"]]) for j, c in enumerate(chunk)
        )
        whole = query["row"].format(pairs=pairs)
        single = [
            (query["row"].format(pairs=query["check_pair"].format(alias=query["single_alias"], expression=c[_check_keys()["dax"]])), c[_check_keys()["name"]])
            for c in chunk
        ]
        main, spare = queries.add("checks", whole, [c[_check_keys()["name"]] for c in chunk], single)
        chunks.append((chunk, main, spare))
    return {"all": checks, "scalar": scalar, "shaped": shaped, "chunks": chunks}


def _checks(answer, planned: dict) -> list[dict]:
    results, alias = [], layout.names()["dax"]["column_alias"]
    for chunk, main, spare in planned["chunks"]:
        if answer.query_error(main) is not None:
            results += [_check(answer, c, file) for c, file in zip(chunk, spare, strict=True)]
            continue
        row = (answer.rows(main) or [{}])[0]
        results += [checks_spec.evaluate(c, row.get(alias.format(index=j))) for j, c in enumerate(chunk)]
    shaped = {id(c): _shaped(answer, c, file) for c, file in planned["shaped"]}
    by_id = {id(c): r for c, r in zip(planned["scalar"], results, strict=True)} | shaped
    return [{**by_id[id(c)], layout.names()["verify"]["source"]: c.get(_check_keys()["source"])} for c in planned["all"]]


def _shaped(answer, check: dict, file) -> dict:
    error = answer.query_error(file)
    if error is not None:
        return _failed(check, error)
    return checks_spec.evaluate_rows(check, answer.rows(file))


def _name(measure: str) -> str:
    return '"' + measure.replace('"', '""') + '"'


def _ref(measure: str) -> str:
    return "[" + measure.replace("]", "]]") + "]"


def _check(answer, check: dict, file) -> dict:
    error = answer.query_error(file)
    if error is not None:
        return _failed(check, error)
    return checks_spec.evaluate(check, answer.rows(file)[0][layout.names()["dax"]["single_alias"]])


def _failed(check: dict, error: str) -> dict:
    names = layout.names()
    keys = names["verify"]
    detail = error[: int(names["limits"]["error_chars"])]
    return {keys["name"]: check[_check_keys()["name"]], keys["status"]: keys["error_status"], keys["detail"]: detail}


def _plan_visuals(queries: requests.Queries, report_dir) -> list:
    planned = []
    for unit in report_query.grouped_queries(report_dir):
        about = [_label({**asdict(v["visual"]), layout.names()["verify"]["detail"]: ""}) for v in unit["visuals"]]
        fallbacks = [(v["query"], label) for v, label in zip(unit["visuals"], about, strict=True)] if len(unit["visuals"]) > 1 else None
        main, spare = queries.add("visuals", unit["query"], about, fallbacks)
        planned.append((unit, main, spare))
    return planned


def _visuals(answer, planned: list, slow: float) -> dict:
    keys = layout.names()["verify"]
    result = {keys["ok"]: 0, keys["empty"]: [], keys["errors"]: [], keys["slow"]: []}
    for unit, main, spare in planned:
        error = answer.query_error(main)
        if error is not None:
            if len(unit["visuals"]) == 1:
                result[keys["errors"]].append(_entry(unit["visuals"][0]["visual"], error))
                continue
            for v, file in zip(unit["visuals"], spare, strict=True):
                _tally(result, v["visual"], _attempt(answer, file, result, v["visual"]))
            continue
        rows = answer.rows(main)
        _slow(result, unit, answer.query_seconds(main), slow)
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


def _attempt(answer, file, result: dict, visual: report_query.Visual) -> list[dict] | None:
    error = answer.query_error(file)
    if error is not None:
        result[layout.names()["verify"]["errors"]].append(_entry(visual, error))
        return None
    return answer.rows(file)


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
    c = command("verify", exchange=True)
    c.arg("--no-report", action="store_true")


def invoke(args):
    project = session.open_project(args.project)
    return run(project, target.Work(session.project_run(project, args), project.report_only), not args.no_report, getattr(args, instructions.dest("json")))
