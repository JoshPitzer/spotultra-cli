from dataclasses import replace

from ... import config, datafiles
from ...core import project as project_spec
from ...core.project import PROJECT_FILE, WORKFLOWS
from ...exchange import layout
from ..shared.session import opening
from . import guide


def run(project_dir: str, name: str | None = None) -> str:
    project = opening.open_project(project_dir)
    if name:
        project = replace(project, workflow=name)
    chosen = config.data(*datafiles.MESSAGES_DEVELOP)["workflow"]["chosen"].format(workflow=project.workflow, path=project.path(PROJECT_FILE))
    if name == WORKFLOWS[1] and not project.report_only:
        following = guide.leaf(guide.section_name("hardening"), project)
    else:
        following = guide.project_guide(project)
    if name:
        project_spec.set_workflow(project, name)
    return guide.join(chosen, following)


def register(command) -> None:
    c = command("workflow")
    c.arg(layout.names()["arguments"]["name"], nargs="?", choices=list(WORKFLOWS))


def invoke(args):
    return run(args.project, args.name)
