from ..shared.publish import deployment, invocation, replacing


def register(command) -> None:
    command("deploy", exchange=True).replace()


def invoke(args):
    project, work = invocation.project_work(args)
    return deployment.deploy_all(project, work, replacing.replacements(args.replace))
