import json
from dataclasses import asdict

from ... import config, datafiles
from ...core import checks as checks_spec
from ...core import dax, settings
from ...core.catalog.layout import REPORT_KIND
from ...core.project import BUILD_DIR, CHECKS_FILE, Project
from ...core.report import query as report_query
from ...exchange import instructions, layout, requests, runs
from ..shared import catalog_context, target
from ..shared.publish.loading import load_model
from ..shared.session import command_run, opening

PARTS = ("columns", "measures", "checks", "visuals")
COLUMNS, MEASURES, CHECKS, VISUALS = PARTS


def _check_keys() -> dict:
    return config.data(*datafiles.PROJECT_SPEC_KEYS)["checks.yaml"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["verify"]


def _chunk() -> int:
    return int(layout.names()["limits"]["query_chunk"])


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
        planned[COLUMNS] = _chunked(queries, COLUMNS, _probed(model), _columns, _column)
    if "measures" in parts:
        planned["measures"] = _chunked(queries, "measures", names, _measures, _measure)
    if "checks" in parts and project.path(CHECKS_FILE).exists():
        tables = [t.name for t in model.tables]
        written = _check_keys()["dax"]
        loaded = [{**c, **({written: dax.quote_tables(str(c[written]), tables)} if written in c else {})} for c in checks_spec.load(project.path(CHECKS_FILE))]
        types = {(t.name.lower(), c.name.lower()): c.type for t in model.tables for c in t.columns}
        planned["checks"] = _plan_checks(queries, loaded, types)
    report_glob = layout.names()["item_folder"].format(name="*", type=layout.item_type(REPORT_KIND))
    report_dir = next(project.path(BUILD_DIR).glob(report_glob), None) if include_report and "visuals" in parts else None
    if report_dir:
        planned["visuals"] = _plan_visuals(queries, report_dir)
    ask = [runs.Ask("queries", found.arguments(), request=queries.request(), own=found.own)] if queries.entries else []
    answers = work.labelled_round(found, ask) if project.report_only else (work.round(ask) if ask else [])
    answer = answers[0] if answers else None
    keys = layout.names()["verify"]
    result = {keys["model"]: work.label or found.model_id} if project.report_only else {keys["model"]: model.name, keys["measures"]: len(names)}
    if "columns" in planned:
        result[keys["column_errors"]] = _errors(answer, planned["columns"])
    if "measures" in planned:
        result[keys["measure_errors"]] = _errors(answer, planned["measures"])
    if "checks" in planned:
        result[keys["checks"]] = _checks(answer, planned["checks"])
    if "visuals" in planned:
        result[keys["visuals"]] = _visuals(
            answer, planned["visuals"], float(settings.rules(catalog_context.root(project), project.report_template)["verify"]["slow_seconds"])
        )
        defaults = report_query.slicer_defaults(report_dir)
        if defaults:
            result[keys["visuals"]][keys["slicer_defaults"]] = defaults
    result[keys["queries"]] = _sent(answer, queries)
    details = save(project, result)
    return result if full else summary(result, str(details))


def save(project: Project, result: dict):
    names = layout.names()
    details = project.work / names["verify"]["file"]
    details.parent.mkdir(parents=True, exist_ok=True)
    details.write_text(json.dumps(result, indent=names["output"]["json_indent"], default=str))
    return details


def merge(first: dict, second: dict) -> dict:
    queries = layout.names()["verify"]["queries"]
    return {**first, **second, queries: first.get(queries, 0) + second.get(queries, 0)}


def summary(result: dict, details: str) -> dict:
    keys, texts = layout.names()["verify"], _texts()
    counted = {keys["measures"]: result[keys["measures"]]} if keys["measures"] in result else {}
    out = {keys["model"]: result[keys["model"]], **counted, keys["measure_errors"]: result.get(keys["measure_errors"], {})}
    out |= {keys["column_errors"]: result.get(keys["column_errors"], {}), keys["queries"]: result[keys["queries"]]}
    if keys["checks"] in result:
        failed = [c for c in result[keys["checks"]] if c[keys["status"]] != keys["pass_status"]]
        out[keys["checks"]] = {keys["passed"]: len(result[keys["checks"]]) - len(failed), keys["failed"]: failed}
    if keys["visuals"] in result:
        visuals = result[keys["visuals"]]
        out[keys["visuals"]] = {
            keys["ok"]: visuals[keys["ok"]],
            keys["empty"]: [_label(e) for e in visuals[keys["empty"]]],
            keys["errors"]: [_label(e) for e in visuals[keys["errors"]]],
        }
        out[keys["visuals"]][keys["queried"]] = visuals[keys["ok"]] + len(visuals[keys["empty"]]) + len(visuals[keys["errors"]])
        out[keys["visuals"]][keys["not_queried"]] = texts["no_query"].format(kinds=config.listed(texts["no_query_kinds"]))
        if visuals[keys["empty"]]:
            out[keys["visuals"]][keys["empty_means"]] = texts["empty_means"]
        if visuals.get(keys["slow"]):
            out[keys["visuals"]][keys["slow"]] = [_label(e) for e in visuals[keys["slow"]]]
            out[keys["visuals"]][keys["slow_means"]] = texts["slow_means"]
        if visuals.get(keys["slicer_defaults"]):
            out[keys["visuals"]][keys["slicer_defaults"]] = texts["slicer_defaults"].format(count=visuals[keys["slicer_defaults"]])
    out[keys["details"]] = details
    return out


def _sent(answer, queries: requests.Queries) -> int:
    if answer is None:
        return 0
    return sum(1 + (len(spare) if _error(answer, main) is not None else 0) for main, spare in queries.files)


def _probed(model) -> list[tuple[str, str]]:
    storage = config.data(*datafiles.FORMATS_TMDL)
    queried = {storage["modes"][key] for key in storage["read_at_query"]}
    return [(t.name, c.name) for t in model.tables for c in t.columns if c.expr or t.mode in queried]


def _chunked(queries: requests.Queries, place: str, members: list, whole, single) -> list:
    planned = []
    size = _chunk()
    for i in range(0, len(members), size):
        chunk = members[i : i + size]
        main, spare = queries.add(place, whole(chunk), [_about(m) for m in chunk], [(single(m), _about(m)) for m in chunk])
        planned.append((chunk, main, spare))
    return planned


def _about(member) -> str:
    return dax.column(*member) if isinstance(member, tuple) else member


def _error(answer, file) -> str | None:
    return answer.query_error(file, int(layout.names()["limits"]["error_chars"]))


def _errors(answer, planned: list) -> dict:
    errors = {}
    for chunk, main, spare in planned:
        if _error(answer, main) is None:
            continue
        for member, file in zip(chunk, spare, strict=True):
            error = _error(answer, file)
            if error is not None:
                about = (
                    config.data(*datafiles.LANGUAGES_DAX)["references"]["member"].format(table=member[0], column=member[1])
                    if isinstance(member, tuple)
                    else member
                )
                errors[about] = error
    return errors


def _measures(chunk: list[str]) -> str:
    query = config.data(*datafiles.LANGUAGES_DAX)["requests"]
    pairs = config.data(*datafiles.LANGUAGES_DAX)["syntax"]["list_separator"].join(
        query["measure_pair"].format(name=dax.string(n), reference=_ref(n)) for n in chunk
    )
    return query["row"].format(pairs=pairs)


def _measure(name: str) -> str:
    query = config.data(*datafiles.LANGUAGES_DAX)["requests"]
    return query["row"].format(pairs=query["measure_pair"].format(name=dax.string(name), reference=_ref(name)))


def _columns(chunk: list[tuple[str, str]]) -> str:
    query = config.data(*datafiles.LANGUAGES_DAX)["requests"]
    pairs = config.data(*datafiles.LANGUAGES_DAX)["syntax"]["list_separator"].join(
        query["named_pair"].format(alias=query["column_alias"].format(index=j), expression=_probe(t, c)) for j, (t, c) in enumerate(chunk)
    )
    return query["row"].format(pairs=pairs)


def _column(member: tuple[str, str]) -> str:
    query = config.data(*datafiles.LANGUAGES_DAX)["requests"]
    return query["row"].format(pairs=query["named_pair"].format(alias=query["single_alias"], expression=_probe(*member)))


def _probe(table: str, column: str) -> str:
    return config.data(*datafiles.LANGUAGES_DAX)["verify"]["column_probe"].format(column=dax.column(table, column))


def _plan_checks(queries: requests.Queries, checks: list[dict], types: dict | None) -> dict:
    scalar = [c for c in checks if checks_spec.kind(c) == _check_keys()["scalar_kind"]]
    shaped = [
        (c, queries.add("checks", checks_spec.query(c, types), c[_check_keys()["name"]])[0])
        for c in checks
        if checks_spec.kind(c) != _check_keys()["scalar_kind"]
    ]
    chunks, query = [], config.data(*datafiles.LANGUAGES_DAX)["requests"]
    size = _chunk()
    for i in range(0, len(scalar), size):
        chunk = scalar[i : i + size]
        pairs = config.data(*datafiles.LANGUAGES_DAX)["syntax"]["list_separator"].join(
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
    results, alias = [], config.data(*datafiles.LANGUAGES_DAX)["requests"]["column_alias"]
    for chunk, main, spare in planned["chunks"]:
        if _error(answer, main) is not None:
            results += [_check(answer, c, file) for c, file in zip(chunk, spare, strict=True)]
            continue
        row = (answer.rows(main) or [{}])[0]
        results += [checks_spec.evaluate(c, row.get(alias.format(index=j))) for j, c in enumerate(chunk)]
    shaped = {id(c): _shaped(answer, c, file) for c, file in planned["shaped"]}
    by_id = {id(c): r for c, r in zip(planned["scalar"], results, strict=True)} | shaped
    return [{**by_id[id(c)], layout.names()["verify"]["source"]: c.get(_check_keys()["source"])} for c in planned["all"]]


def _shaped(answer, check: dict, file) -> dict:
    error = _error(answer, file)
    if error is not None:
        return _failed(check, error)
    return checks_spec.evaluate_rows(check, answer.rows(file))


def _ref(measure: str) -> str:
    reference = config.data(*datafiles.LANGUAGES_DAX)["references"]
    return reference["measure"].format(name=measure.replace(reference["close"], reference["close_escaped"]))


def _check(answer, check: dict, file) -> dict:
    error = _error(answer, file)
    if error is not None:
        return _failed(check, error)
    return checks_spec.evaluate(check, answer.rows(file)[0][config.data(*datafiles.LANGUAGES_DAX)["requests"]["single_alias"]])


def _failed(check: dict, error: str) -> dict:
    keys = layout.names()["verify"]
    return {keys["name"]: check[_check_keys()["name"]], keys["status"]: keys["error_status"], keys["detail"]: error}


def _plan_visuals(queries: requests.Queries, report_dir) -> list:
    planned = []
    for unit in report_query.grouped_queries(report_dir):
        about = [_label({**_record(v["visual"]), layout.names()["verify"]["detail"]: ""}) for v in unit["visuals"]]
        fallbacks = [(v["query"], label) for v, label in zip(unit["visuals"], about, strict=True)] if len(unit["visuals"]) > 1 else None
        main, spare = queries.add("visuals", unit["query"], about, fallbacks)
        planned.append((unit, main, spare))
    return planned


def _visuals(answer, planned: list, slow: float) -> dict:
    keys = layout.names()["verify"]
    result = {keys["ok"]: 0, keys["empty"]: [], keys["errors"]: [], keys["slow"]: []}
    for unit, main, spare in planned:
        error = _error(answer, main)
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
            result[layout.names()["verify"]["slow"]].append(_entry(v["visual"], _texts()["seconds"].format(seconds=seconds)))


def _attempt(answer, file, result: dict, visual: report_query.Visual) -> list[dict] | None:
    error = _error(answer, file)
    if error is not None:
        result[layout.names()["verify"]["errors"]].append(_entry(visual, error))
        return None
    return answer.rows(file)


def _tally(result: dict, visual: report_query.Visual, rows: list[dict] | None) -> None:
    if rows is None:
        return
    keys, texts = layout.names()["verify"], _texts()
    if any(v is not None for r in rows for v in r.values()):
        result[keys["ok"]] += 1
    else:
        result[keys["empty"]].append(
            _entry(visual, config.data(*datafiles.MESSAGES_COMMON)["values"]["blank"] if visual.fields == visual.measures else texts["no_rows"])
        )


def _record(visual: report_query.Visual) -> dict:
    keys = layout.names()["verify"]["visual_entry"]
    return {keys[field]: value for field, value in asdict(visual).items()}


def _entry(visual: report_query.Visual, detail: str) -> dict:
    return {**_record(visual), layout.names()["verify"]["detail"]: detail}


def _label(entry: dict) -> str:
    keys, texts = layout.names()["verify"], _texts()
    shown = keys["visual_entry"]
    title = texts["label_title"].format(title=entry[shown["title"]]) if entry[shown["title"]] else ""
    fields = layout.texts()["joins"]["list"].join(entry[shown["fields"]])
    return texts["label"].format(page=entry[shown["page"]], type=entry[shown["type"]], title=title, fields=fields, detail=entry[keys["detail"]])


def register(command) -> None:
    c = command("verify", exchange=True)
    c.arg(instructions.option("no_report"), action="store_true")


def invoke(args):
    project = opening.open_project(args.project)
    work = target.Work(command_run.project_run(project, args), project.report_only)
    return run(project, work, not getattr(args, instructions.dest("no_report")), getattr(args, instructions.dest("json")))
