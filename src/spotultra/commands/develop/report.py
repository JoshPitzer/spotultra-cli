from ...exchange import layout
from ..shared.publish import building, deployment, invocation, replacing


def register(command) -> None:
    c = command("report", exchange=True)
    c.arg(layout.names()["arguments"]["action"], choices=[layout.names()["actions"]["build"], layout.names()["actions"]["deploy"]])
    c.replace()


def invoke(args):
    project, work = invocation.project_work(args)
    if args.action == layout.names()["actions"]["build"]:
        return building.build_report(project, work)
    return deployment.deploy_report(project, work, replacing.replacements(args.replace))
