from ...core.project import Project
from ...errors import ProjectError
from ...service import powerbi
from ..shared import publish, session, state, target


def run(project: Project, model: str) -> dict:
    if not model or not model.strip():
        raise ProjectError("remove-model requires an explicit semantic model name or id")
    target.refuse_model_commands(project, "remove-model")
    workspace, model_id = publish.deployed(project, model)
    powerbi.delete_model(workspace, model_id)
    forgotten = state.forget(project, workspace, model_id)
    return {"workspace_id": workspace, "model_id": model_id, "requested_model": model, "deleted": True, **({"forgotten": forgotten} if forgotten else {})}


def register(command) -> None:
    c = command("remove-model")
    c.arg("--model", required=True)


def invoke(args):
    return run(session.open_project(args.project), args.model)
