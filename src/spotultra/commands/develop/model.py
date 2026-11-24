from ...exchange import instructions, layout
from ..shared.publish import building, deployment, invocation, replacing


def register(command) -> None:
    c = command("model", exchange=True)
    c.arg(layout.names()["arguments"]["action"], choices=[layout.names()["actions"]["build"], layout.names()["actions"]["deploy"]])
    c.arg(instructions.option("no_refresh"), action="store_true")
    c.replace()


def invoke(args):
    project, work = invocation.project_work(args)
    if args.action == layout.names()["actions"]["build"]:
        return building.build_model(project)
    return deployment.deploy_model(project, work, not getattr(args, instructions.dest("no_refresh")), replacing.replacements(args.replace))
