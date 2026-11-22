from ..shared import publish


def register(command) -> None:
    command("deploy", exchange=True).replace()


def invoke(args):
    project, work = publish.project_work(args)
    return publish.deploy_all(project, work, publish.replacements(args.replace))
