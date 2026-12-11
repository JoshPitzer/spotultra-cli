from ....core.catalog.layout import MODEL_KIND, REPORT_KIND
from ....core.model import policy
from ....core.model.semantic import Model
from ....core.project import Project
from ....exchange import layout, runs
from .. import connect, target
from .bind_refresh import bind_and_refresh
from .building import build_model, build_report
from .deploying import deploy_ask, deploy_decision, recorded_deploy
from .loading import load_model, model_for_report
from .refreshing import changed_policy_tables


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
    result = {
        keys["model"]: name,
        keys["id"]: item_id,
        keys["created"]: deployed.value("created"),
        keys["tables"]: built[keys["tables"]],
        keys["measures"]: built[keys["measures"]],
        keys["warnings"]: built[keys["warnings"]],
    }
    fingerprints = policy.fingerprints(model or load_model(project)[0])
    full = work.decide(layout.names()["decisions"]["full_refresh"], lambda: [] if deployed.value("created") else changed_policy_tables(project, fingerprints))
    found = target.ModelTarget(workspace, item_id, MODEL_KIND)
    plan = connect.plan(sources, connections, project)
    result.update(bind_and_refresh(project, work, found, plan, True, refresh, bind_empty=False, full_tables=full, fingerprints=fingerprints))
    return result


def deploy_report(project: Project, work: target.Work, replace: dict | None = None) -> dict:
    workspace = project.workspace
    bound = target.resolve(project)
    model, found, [named] = model_for_report(project, work, [target.workspace_ask(bound.workspace_id)])
    bound = found or bound
    built = build_report(project, work, model, bound, target.workspace_name(named))
    keys = layout.names()["result"]
    name, item_id, deployed = deploy_built_report(project, work, built[keys["folder"]], workspace, bound.model_id, replace)
    return {
        keys["report"]: name,
        keys["id"]: item_id,
        keys["created"]: deployed.value("created"),
        keys["pages"]: built[keys["pages"]],
        keys["visuals"]: built[keys["visuals"]],
        **({keys["navigation_check"]: built[keys["navigation_check"]]} if keys["navigation_check"] in built else {}),
        keys["url"]: deployed.value("url"),
    }


def deploy_built_report(project: Project, work: target.Work, folder, workspace: str, model_id: str, replace: dict | None = None) -> tuple:
    ask, parts, name = deploy_ask(
        work, lambda: deploy_decision(project, REPORT_KIND, workspace, replace), REPORT_KIND, workspace, folder, model_id
    )
    [deployed] = work.round([ask])
    item_id = recorded_deploy(project, work, deployed, REPORT_KIND, name, workspace, parts, model_id=model_id)
    return name, item_id, deployed


def deploy_all(project: Project, work: target.Work, replace: dict | None = None) -> dict:
    target.refuse_model_commands(project, "deploy")
    return {layout.names()["result"]["model"]: deploy_model(project, work, replace=replace)}
