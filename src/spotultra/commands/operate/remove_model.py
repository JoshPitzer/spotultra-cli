from ...core.catalog.layout import MODEL_KIND
from ...core.project import Project
from ...errors import ProjectError
from ...exchange import instructions, layout
from ..shared import state, target
from ..shared.publish import removal
from ..shared.session import command_run, opening


def run(project: Project, work: target.Work, model: str) -> dict:
    if not model or not model.strip():
        raise ProjectError(instructions.text("remove_model_needs"))
    target.refuse_model_commands(project, "remove-model")
    found = target.resolve(project, model.strip())
    foreign = None if found.own else instructions.text("foreign_item", kind=MODEL_KIND, item=found.model_id)
    [answer] = work.round([removal.delete_ask(found, foreign)])
    answer.ok()
    forgotten = []
    work.apply(answer, lambda: forgotten.append(state.forget(project, found.workspace_id, found.model_id)))
    count = sum(forgotten)
    records, result = layout.names()["records"], layout.names()["result"]
    return {
        records["workspace_id"]: found.workspace_id,
        records["model_id"]: found.model_id,
        result["requested_model"]: model,
        result["deleted"]: True,
        **({result["forgotten"]: count} if count else {}),
    }


def register(command) -> None:
    c = command("remove-model", exchange=True)
    c.arg(instructions.option("model"), required=True)


def invoke(args):
    project = opening.open_project(args.project)
    return run(project, target.Work(command_run.project_run(project, args), project.report_only), getattr(args, instructions.dest("model")))
