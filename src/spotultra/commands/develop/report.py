from ..shared import publish, session


def register(command) -> None:
    c = command("report")
    c.arg("action", choices=["build", "deploy"])
    c.replace()


def invoke(args):
    project = session.open_project(args.project)
    return publish.build_report(project) if args.action == "build" else publish.deploy_report(project, args.replace)
