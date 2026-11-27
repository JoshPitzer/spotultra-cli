import json

import yaml

from .... import config, datafiles
from ....core.catalog.layout import REPORT_KIND
from ....core.project import REPORT_FILE, Project
from ....exchange import layout, runs
from ...shared import catalog_context, connect, state, target
from . import messages

_MODEL_KEYS = tuple(layout.names()["members"]["model_evidence"])


_REFRESH_KEYS = tuple(layout.names()["members"]["refresh_evidence"])


_SCHEDULE_KEYS = tuple(layout.names()["members"]["schedule_evidence"])


_REPORT_KEYS = tuple(layout.names()["members"]["report_evidence"])


def gather(project: Project, work: target.Work) -> dict:
    names = layout.names()
    records, evidence = names["records"], names["evidence"]
    arguments = layout.tools()["arguments"]
    found = target.resolve(project)
    report = state.item(project, REPORT_KIND) if project.report_only else {}
    asks = [runs.Ask(role, found.arguments(), own=found.own) for role in ("model", "data_sources", "history", "schedule")]
    if not project.report_only:
        asks.append(runs.Ask("connections"))
    elif report.get(records["item_id"]):
        asks.append(
            runs.Ask(
                "report",
                {arguments["workspace"]: report.get(records["workspace_id"]) or project.workspace, arguments["item"]: report[records["item_id"]]},
                own=REPORT_KIND,
            )
        )
    work.labelled = True
    answers = work.round(asks)
    filed = _lasting(answers[0].subject, [found.model_id, report.get(records["item_id"])])
    model = answers[0].answer(*layout.item_place("model")) or {}
    work.label = str(model.get(target.member("model_name")) or "") or None
    inspected = {
        records["workspace_id"]: found.workspace_id,
        records["model_id"]: found.model_id,
        evidence["model"]: _pick(model, _MODEL_KEYS),
        evidence["datasources"]: _datasources(answers[1]),
        evidence["refresh_history"]: _history(answers[2].answer(*layout.item_place("history")) or []),
        evidence["refresh_schedule"]: {
            k: evidence["list_separator"].join(v) if isinstance(v, list) else v
            for k, v in _pick(answers[3].answer(*layout.item_place("schedule")) or {}, _SCHEDULE_KEYS).items()
        },
    }
    if project.report_only:
        if report.get(records["item_id"]):
            deployed = answers[4].answer(*layout.item_place("report")) or {}
            inspected[evidence["report"]] = _pick(deployed, _REPORT_KEYS)
            inspected[evidence["report_bound_to_intended_model"]] = deployed.get(target.member("report_dataset")) == found.model_id
        elif project.path(REPORT_FILE).exists():
            default_name = catalog_context.item(REPORT_KIND, catalog_context.root(project), project.name, project.requirement)
            spec = yaml.safe_load(project.path(REPORT_FILE).read_text()) or {}
            inspected[evidence["report"]] = {
                evidence["name"]: spec.get(config.data(*datafiles.PROJECT_SPEC_KEYS)[REPORT_FILE]["name"], default_name),
                evidence["deployed"]: False,
            }
        binding = _referenced(project)
    else:
        binding = [vars(m) for m in connect.plan(answers[1], answers[4], project)]
    return {"inspected": inspected, "binding": binding, "answers": filed}


def _lasting(subject: layout.Subject, items: list) -> dict:
    names = layout.names()
    separator, places = str(names["answer"]["separator"]), [layout.item_place(name) for name in names["evidence"]["answer_places"]]
    found = {}
    for item in filter(None, items):
        folder = subject.downloads / str(item)
        kept = [separator.join(place) for place in places if folder.joinpath(*place).exists()]
        if kept:
            found[str(folder)] = kept
    return found


def _datasources(answer) -> list[dict] | dict:
    names = layout.names()
    members, evidence, filed = names["members"], names["evidence"], names["answer"]
    found = answer.document(*layout.item_place("data_sources"))
    if filed["error"] in found:
        return {evidence["error"]: str(found[filed["error"]])}
    return [{evidence["type"]: d.get(members["datasource_type"]), **(d.get(members["connection_details"]) or {})} for d in found.get(filed["answer"]) or []]


def _pick(data, keys: tuple[str, ...]):
    return {k: data[k] for k in keys if isinstance(data, dict) and data.get(k) not in (None, "", [])}


def _history(entries: list[dict]) -> list[dict]:
    out, explained = [], False
    exception, error = layout.names()["members"]["refresh_exception"], layout.names()["evidence"]["error"]
    for entry in entries:
        item = _pick(entry, _REFRESH_KEYS)
        if not explained and isinstance(entry, dict) and entry.get(exception):
            item[error] = _error(entry[exception])
            explained = True
        out.append(item)
    return out


def _error(raw: str) -> str:
    if raw:
        names, texts = layout.names(), layout.texts()["evidence"]
        described, coded = names["members"]["error_description"], names["members"]["error_code"]
        limit = int(names["limits"]["evidence_error_chars"])
        try:
            data = json.loads(raw)
        except ValueError:
            data = {described: str(raw)}
        description = messages.texts()["space"].join(str(data.get(described) or data.get(coded) or "").split())
        more = texts["more"] if len(description) > limit else ""
        return texts["error"].format(code=data.get(coded, texts["no_code"]), description=description[:limit], more=more)
    return ""


def _referenced(project: Project) -> dict:
    keys = layout.names()["binding_record"]
    return {
        keys["referenced_model"]: project.model,
        keys["model_workspace"]: project.model_workspace or project.workspace,
        keys["managed_here"]: False,
        keys["note"]: messages.texts()["referenced_note"],
    }
