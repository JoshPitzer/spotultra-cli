from ...exchange import layout
from ..shared import publish


def register(command) -> None:
    c = command("report", exchange=True)
    c.arg(layout.names()["arguments"]["action"], choices=[layout.names()["actions"]["build"], layout.names()["actions"]["deploy"]])
    c.replace()


def invoke(args):
    project, work = publish.project_work(args)
    if args.action == layout.names()["actions"]["build"]:
        return publish.build_report(project, work)
    return publish.deploy_report(project, work, publish.replacements(args.replace))
