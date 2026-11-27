from pathlib import Path

from .... import config
from ....core import pbip
from ....core.catalog.layout import MODEL_KIND, REPORT_KIND
from ....core.project import Project
from ....errors import ProjectError
from ....exchange import instructions, layout, outcomes, runs
from .. import state, target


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
    ask = prepared_deploy(kind, workspace, item_type, name, Path(folder).name, parts, item, bool(decision.get(keys["replaced"])))
    return ask, parts, name


def prepared_deploy(kind: str, workspace: str, item_type: str, name: str, folder_name: str, parts: list[dict], item: str | None, replaced: bool) -> runs.Ask:
    request_keys, arguments = layout.tools()["requests"]["deploy"], layout.tools()["arguments"]
    return runs.Ask(
        "deploy",
        {arguments["workspace"]: workspace, arguments["type"]: item_type, arguments["item"]: item},
        request={request_keys["display_name"]: name, request_keys["payload"]: folder_name},
        payload=(folder_name, parts),
        own=kind if item and not replaced else None,
        foreign=instructions.text("foreign_item", kind=kind, item=item) if replaced else None,
        change=instructions.change("update" if item else "create", type=item_type, name=name, item=item),
    )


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
