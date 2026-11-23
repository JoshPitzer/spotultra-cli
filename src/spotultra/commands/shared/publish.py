import json
from pathlib import Path

from ... import config
from ...core import library, mcode, naming, pbip, settings
from ...core.catalog.layout import NAMING_KINDS
from ...core.discovery import models
from ...core.model import policy, tmdl
from ...core.model import spec as model_spec
from ...core.model.semantic import Model
from ...core.project import BUILD_DIR, DISCOVERY_DIR, MODEL_FILE, PROJECT_FILE, REPORT_FILE, Project, fill, is_guid, resolve_source
from ...core.report import theme as report_theme
from ...core.report import writer as report_writer
from ...errors import ProjectError, ServiceError
from ...exchange import instructions, layout, outcomes, requests, runs
from . import connect, report_members, session, state, target

MODEL_KIND, REPORT_KIND = NAMING_KINDS[0], NAMING_KINDS[1]
MESSAGES = ("messages", "shared.yaml")


def _texts() -> dict:
    return config.data(*MESSAGES)["publish"]


def load_model(project: Project) -> tuple[Model, list[str]]:
    target.refuse_model_commands(project, MODEL_FILE)
    rules = settings.rules(project.dir, project.requirement, project.report_template)
    return model_spec.load(project.path(MODEL_FILE), model_source(project), rules=rules, name=model_name(project))


def model_for_report(project: Project, work: target.Work, also: list[runs.Ask] | None = None) -> tuple[Model, target.ModelTarget | None, list]:
    if project.report_only:
        found = target.resolve(project)
        model, answers = work.shape(found, also)
        return model, found, answers
    return load_model(project)[0], None, work.round(also) if also else []


def parse_model(project: Project) -> tuple[Model, list[str], list[str], dict]:
    rules = settings.rules(project.dir, project.requirement, project.report_template)
    return model_spec.parse(project.path(MODEL_FILE), model_source(project), rules=rules, name=model_name(project))


def model_name(project: Project) -> str:
    return naming.item(MODEL_KIND, project.dir, project.name, project.requirement)


def model_source(project: Project) -> dict | None:
    if not project.source:
        return None
    try:
        resolved = resolve_source(project)
    except ProjectError as e:
        return {"error": str(e)}
    names, source_keys, name = layout.names(), library.spec_keys()["source"], models.COLUMNS["name"]
    item = source_keys["item"]
    table_m = resolved[source_keys["table_m"]].strip()
    needed = set(mcode.PLACEHOLDER.findall(table_m)) - {name}
    rows, kinds_of = _profile_rows(project)
    template = project.source.get(library.spec_keys()[PROJECT_FILE]["template"], names["profile_source"]["laid_over"])

    def navigate(reference, kinds: dict | None = None) -> str:
        if isinstance(reference, dict):
            given = {**({item: reference[name]} if name in reference else {}), **reference}
            return fill(table_m, given, _kinds(given, rows, kinds_of) if kinds is None else _item_kind(kinds, reference))
        values = {name: reference}
        if needed:
            row = rows.get(reference)
            if row is None:
                texts = _texts()
                mapping = layout.texts()["joins"]["list"].join(texts["mapping_entry"].format(key=k) for k in sorted(needed | {name}))
                profile = names["work_files"]["profile_json"]
                shown = {"reference": reference, "template": template, "needed": sorted(needed), "profile": profile, "mapping": mapping}
                raise ProjectError(texts["navigate_needs"].format(**shown))
            values = {item: reference, **{k: "" if v is None else v for k, v in row.items()}, **values}
        return fill(table_m, values, _item_kind(kinds_of.get(reference) or {}, rows.get(reference) or {}))

    return {"expressions": resolved["expressions"], "navigate": navigate}


def _item_kind(kinds: dict, row: dict) -> dict:
    name, item = models.COLUMNS["name"], library.spec_keys()["source"]["item"]
    return {**({item: kinds[name]} if name in kinds and item not in row else {}), **kinds}


def _kinds(given: dict, rows: dict, kinds_of: dict) -> dict:
    name = models.COLUMNS["name"]
    row, kinds = rows.get(given.get(name)) or {}, kinds_of.get(given.get(name)) or {}
    return _item_kind({k: kind for k, kind in kinds.items() if k in row and str(row[k]) == str(given.get(k))}, given)


def _profile_rows(project: Project) -> tuple[dict[str, dict], dict[str, dict]]:
    path = project.work / DISCOVERY_DIR / layout.names()["work_files"]["profile_json"]
    if not path.exists():
        return {}, {}
    keys = layout.names()["profile_record"]
    try:
        tables = json.loads(path.read_text()).get(keys["tables"]) or []
    except ValueError:
        return {}, {}
    held = {t[keys["name"]]: t.get(keys["source"]) or {models.COLUMNS["name"]: t[keys["name"]]} for t in tables}
    return held, {t[keys["name"]]: t.get(keys["source_kinds"]) or {} for t in tables}


def build_model(project: Project, loaded: tuple[Model, list[str]] | None = None) -> dict:
    model, warnings = loaded or load_model(project)
    folder = tmdl.write(model, project.path(BUILD_DIR))
    keys = layout.names()["result"]
    return {
        keys["folder"]: str(folder),
        keys["tables"]: len(model.tables),
        **model.counts(),
        keys["relationships"]: len(model.relationships),
        keys["warnings"]: warnings,
    }


def palette_queries(project: Project, spec: dict, model: Model, template: dict) -> tuple[list, requests.Queries | None]:
    look = report_theme.Theme.from_data(template["theme"], template["layout"], project.theme)
    template = {**template, "layout": look.layout}
    wanted = report_members.queries(spec, model, template)
    if not wanted:
        return [], None
    queries = requests.Queries().folders("palette")
    return [(key, queries.add("palette", query, key)[0]) for key, query in wanted], queries


def palette_members(wanted: list, answer: outcomes.Answers) -> dict:
    return report_members.values({key: answer.rows(file) for key, file in wanted})


def report_palette_members(project: Project, spec: dict, model: Model, template: dict, work: target.Work, bound: target.ModelTarget | None) -> dict:
    wanted, queries = palette_queries(project, spec, model, template)
    if queries is None:
        return {}
    if bound is None:
        bound = target.own(project)
        if bound is None:
            raise ServiceError(instructions.text("palette_unbound"))
    [answer] = work.round([runs.Ask("queries", bound.arguments(), request=queries.request(), own=bound.own)])
    return palette_members(wanted, answer)


def build_report(
    project: Project,
    work: target.Work,
    model: Model | None = None,
    bound: target.ModelTarget | None = None,
    workspace_name: str = "",
    members: dict | None = None,
) -> dict:
    if model is None:
        model, bound, _ = model_for_report(project, work)
    spec = report_writer.load(project.path(REPORT_FILE))
    if project.report_only:
        spec.setdefault(
            config.data("project", "spec-keys.yaml")["report.yaml"]["name"], naming.item(REPORT_KIND, project.dir, project.name, project.requirement)
        )
    names = layout.names()
    data_source = names["xmla_source"].format(endpoint=config.get("cloud", "powerbi_xmla"), workspace=workspace_name)
    template = settings.report_template(project.dir, project.requirement, project.theme, project.report_template)
    if members is None:
        members = report_palette_members(project, spec, model, template, work, bound)
    model_id = bound.model_id if bound is not None and workspace_name else None
    result = report_writer.write(
        spec, model, project.path(BUILD_DIR), template, data_source, model_id, project.path(REPORT_FILE), project.theme, palette_members=members
    )
    folder = names["result"]["folder"]
    return {**result, folder: str(result[folder])}


def deploy_decision(project: Project, kind: str, workspace: str, replace: dict | None) -> dict:
    keys, records = layout.names()["decision"], layout.names()["records"]
    actions = keys["actions"]
    chosen = (replace or {}).get(kind)
    if chosen:
        return {keys["action"]: actions["update"], keys["item"]: chosen, keys["replaced"]: True}
    known = state.item(project, kind)
    if known.get(records["item_id"]) and known.get(records["workspace_id"]) == workspace:
        return {keys["action"]: actions["update"], keys["item"]: known[records["item_id"]]}
    return {keys["action"]: actions["create"]}


def deploy_ask(
    work: target.Work, decide, kind: str, workspace: str, folder: str | Path, model_id: str | None = None, decision: str | None = None
) -> tuple[runs.Ask, list[dict], str]:
    item_type, name = pbip.identify(Path(folder))
    parts = pbip.parts(Path(folder))
    if item_type == layout.item_type(REPORT_KIND):
        try:
            parts = pbip.bind_for_service(parts, model_id)
        except ValueError as error:
            raise ProjectError(str(error)) from None
    decision = work.decide(str(decision or layout.names()["decisions"]["deploy"]).format(kind=kind), decide)
    keys = layout.names()["decision"]
    item = decision.get(keys["item"]) if decision.get(keys["action"]) == keys["actions"]["update"] else None
    request_keys, arguments = layout.tools()["requests"]["deploy"], layout.tools()["arguments"]
    ask = runs.Ask(
        "deploy",
        {arguments["workspace"]: workspace, arguments["type"]: item_type, arguments["item"]: item},
        request={request_keys["display_name"]: name, request_keys["payload"]: Path(folder).name},
        payload=(Path(folder).name, parts),
        own=kind if item and not decision.get(keys["replaced"]) else None,
        foreign=instructions.text("foreign_item", kind=kind, item=item) if decision.get(keys["replaced"]) else None,
        change=instructions.change("update" if item else "create", type=item_type, name=name, item=item),
    )
    return ask, parts, name


def recorded_deploy(project: Project, work: target.Work, answer: outcomes.Answers, kind: str, name: str, workspace: str, parts: list[dict], **more) -> str:
    item_id = str(answer.value("item_id"))
    keys = layout.names()["records"]
    recorded = {
        keys["name"]: name,
        keys["workspace_id"]: workspace,
        keys["item_id"]: item_id,
        keys["definition_sha256"]: pbip.digest(parts),
        keys["deployed_at"]: config.now(),
        **more,
    }
    if layout.item_type(kind) == layout.item_type(MODEL_KIND):
        recorded.update({keys["refresh_id"]: None, keys["refresh_request_id"]: None, keys["refresh_status"]: None})
    work.apply(answer, lambda: state.record(project, kind, **recorded))
    return item_id


def refresh_ask(found: target.ModelTarget, full_tables: list[str] | None = None) -> runs.Ask:
    request = {layout.tools()["requests"]["refresh"]["full_tables"]: full_tables} if full_tables else None
    return runs.Ask("refresh", found.arguments(), request=request, own=found.own, change=instructions.change("refresh", item=found.model_id))


def changed_policy_tables(project: Project, fingerprints: dict[str, str]) -> list[str]:
    recorded = (state.item(project, MODEL_KIND) or {}).get(layout.names()["records"]["policy_tables"]) or {}
    return sorted(name for name, found in fingerprints.items() if name in recorded and recorded[name] != found)


def refreshed(answer: outcomes.Answers) -> dict:
    files = answer.listing(*layout.item_place("refresh_runs"))
    if files:
        found = answer.answer(*layout.item_place("refresh_runs"), files[-1].name)
        if isinstance(found, dict):
            return found
    return {target.member("refresh_status"): answer.value("status")}


def delete_ask(found: target.ModelTarget, foreign: str | None = None) -> runs.Ask:
    return runs.Ask("delete", found.arguments(), own=found.own, foreign=foreign, change=instructions.change("delete", item=found.model_id))


def deploy_model(
    project: Project, work: target.Work, refresh: bool = True, replace: dict | None = None, built: dict | None = None, model: Model | None = None
) -> dict:
    if built is None:
        loaded = load_model(project)
        built, model = build_model(project, loaded), loaded[0]
    workspace = project.workspace
    keys = layout.names()["result"]
    ask, parts, name = deploy_ask(work, lambda: deploy_decision(project, MODEL_KIND, workspace, replace), MODEL_KIND, workspace, built[keys["folder"]])
    item = ask.arguments[layout.tools()["arguments"]["item"]] or runs.Later(ask, "item_id")
    deployed, sources, connections = work.round([ask, *connect.reads(item, workspace, MODEL_KIND)])
    item_id = recorded_deploy(project, work, deployed, MODEL_KIND, name, workspace, parts)
    companions = keys["card_companions"]
    result = {
        keys["model"]: name,
        keys["id"]: item_id,
        keys["created"]: deployed.value("created"),
        keys["tables"]: built[keys["tables"]],
        keys["measures"]: built[keys["measures"]],
        **({companions: built[companions]} if companions in built else {}),
        keys["warnings"]: built[keys["warnings"]],
    }
    fingerprints = policy.fingerprints(model or load_model(project)[0])
    full = work.decide(layout.names()["decisions"]["full_refresh"], lambda: [] if deployed.value("created") else changed_policy_tables(project, fingerprints))
    found = target.ModelTarget(workspace, item_id, MODEL_KIND)
    plan = connect.plan(sources, connections, project)
    result.update(bind_and_refresh(project, work, found, plan, True, refresh, bind_empty=False, full_tables=full, fingerprints=fingerprints))
    return result


def bind_and_refresh(
    project: Project,
    work: target.Work,
    found: target.ModelTarget,
    matches: list,
    rebind: bool,
    refresh: bool,
    kind: str = MODEL_KIND,
    bind_empty: bool = True,
    full_tables: list[str] | None = None,
    fingerprints: dict[str, str] | None = None,
) -> dict:
    if not (rebind or refresh):
        return {}
    binds = rebind and (bind_empty or any(not connect.kept(m) for m in matches))
    asks = ([connect.bind_ask(found, matches)] if binds else []) + ([refresh_ask(found, full_tables)] if refresh else [])
    answers = work.round(asks) if asks else []
    result = {}
    keys, records = layout.names()["result"], layout.names()["records"]
    if rebind:
        result[keys["connections"]] = connect.bound(matches)
        ids = connect.bound_ids(result[keys["connections"]])
        recorded = {records["connection_setting"]: connect.named(project), records["connection_ids"]: ids}
        if binds:
            work.apply(answers[0].ok(), lambda: state.record(project, kind, **recorded))
        else:
            state.record(project, kind, **recorded)
    if refresh:
        result[keys["refresh"]] = refreshed(answers[-1])
        if full_tables:
            result[keys["full_refresh"]] = full_tables
        work.apply(answers[-1], lambda: record_refresh(project, result[keys["refresh"]], kind, fingerprints))
    return result


def refresh_succeeded(status) -> bool:
    return status in layout.names()["members"]["refresh_succeeded"]


def record_refresh(project: Project, refresh: dict, kind: str = MODEL_KIND, fingerprints: dict[str, str] | None = None) -> None:
    status = refresh.get(target.member("refresh_status"))
    if refresh_succeeded(status):
        keys = layout.names()["records"]
        recorded = {
            keys["refreshed_at"]: config.now(),
            keys["refresh_id"]: refresh.get(target.member("refresh_id")),
            keys["refresh_request_id"]: refresh.get(target.member("refresh_request")),
            keys["refresh_status"]: status,
            **({keys["policy_tables"]: fingerprints} if fingerprints is not None else {}),
        }
        state.record(project, kind, **recorded)


def deploy_report(project: Project, work: target.Work, replace: dict | None = None) -> dict:
    workspace = project.workspace
    bound = target.resolve(project)
    model, found, [named] = model_for_report(project, work, [target.workspace_ask(bound.workspace_id)])
    bound = found or bound
    built = build_report(project, work, model, bound, target.workspace_name(named))
    keys = layout.names()["result"]
    ask, parts, name = deploy_ask(
        work, lambda: deploy_decision(project, REPORT_KIND, workspace, replace), REPORT_KIND, workspace, built[keys["folder"]], bound.model_id
    )
    [deployed] = work.round([ask])
    item_id = recorded_deploy(project, work, deployed, REPORT_KIND, name, workspace, parts, model_id=bound.model_id)
    return {
        keys["report"]: name,
        keys["id"]: item_id,
        keys["created"]: deployed.value("created"),
        keys["pages"]: built[keys["pages"]],
        keys["visuals"]: built[keys["visuals"]],
        keys["url"]: deployed.value("url"),
    }


def deploy_all(project: Project, work: target.Work, replace: dict | None = None) -> dict:
    target.refuse_model_commands(project, "deploy")
    return {layout.names()["result"]["model"]: deploy_model(project, work, replace=replace)}


def connection_plan(project: Project, work: target.Work, model: str | None = None) -> list[dict]:
    found = target.resolve(project, model)
    sources, connections = work.round(connect.reads(found, found.workspace_id, found.own))
    return [vars(m) for m in connect.plan(sources, connections, project)]


def replacements(given: list[str] | None, allowed: tuple[str, ...] = NAMING_KINDS) -> dict:
    found = {}
    for value in given or []:
        key, sep, guid = str(value).partition(layout.names()["replace_separator"])
        if not sep or key not in allowed or not is_guid(guid.strip()):
            raise ProjectError(instructions.text("replace_kinds", value=value, keys=config.listed(allowed)))
        found[key] = guid.strip()
    return found


def project_work(args) -> tuple[Project, target.Work]:
    project = session.open_project(args.project)
    return project, target.Work(session.project_run(project, args), project.report_only)
