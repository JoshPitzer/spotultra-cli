from ... import config
from ...core import project as project_spec
from ...core.project import PROJECT_FILE, WORKFLOWS
from ...exchange import layout
from . import guide

MESSAGES = ("messages", "develop.yaml")


def run(project_dir: str, name: str | None = None) -> str:
    if name:
        project_spec.set_workflow(project_dir, name)
    project = project_spec.load(project_dir)
    chosen = config.data(*MESSAGES)["workflow"]["chosen"].format(workflow=project.workflow, path=project.path(PROJECT_FILE))
    if name == WORKFLOWS[1] and not project.report_only:
        return guide.join(chosen, guide.leaf(guide.section_name("hardening"), project))
    return guide.join(chosen, guide.run(project_dir))


def register(command) -> None:
    c = command("workflow")
    c.arg(layout.names()["arguments"]["name"], nargs="?", choices=list(WORKFLOWS))


def invoke(args):
    return run(args.project, args.name)
