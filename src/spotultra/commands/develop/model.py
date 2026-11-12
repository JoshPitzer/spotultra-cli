from ..shared import publish, session


def register(command) -> None:
    c = command("model")
    c.arg("action", choices=["build", "deploy"])
    c.arg("--no-refresh", action="store_true")
    c.replace()


def invoke(args):
    project = session.open_project(args.project)
    return publish.build_model(project) if args.action == "build" else publish.deploy_model(project, not args.no_refresh, args.replace)
