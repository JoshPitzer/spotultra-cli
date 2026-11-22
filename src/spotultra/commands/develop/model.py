from ...exchange import layout
from ..shared import publish


def register(command) -> None:
    c = command("model", exchange=True)
    c.arg(layout.names()["arguments"]["action"], choices=[layout.names()["actions"]["build"], layout.names()["actions"]["deploy"]])
    c.arg("--no-refresh", action="store_true")
    c.replace()


def invoke(args):
    project, work = publish.project_work(args)
    if args.action == layout.names()["actions"]["build"]:
        return publish.build_model(project)
    return publish.deploy_model(project, work, not args.no_refresh, publish.replacements(args.replace))
