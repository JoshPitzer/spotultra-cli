from ..shared import publish, session


def register(command) -> None:
    command("deploy").replace()


def invoke(args):
    return publish.deploy_all(session.open_project(args.project), args.replace)
