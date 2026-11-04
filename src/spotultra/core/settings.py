from pathlib import Path

from ..errors import SpecError
from . import catalog
from .report import theme


def report_template(project_dir: Path | None, requirement: str | None = None, override: dict | None = None) -> dict:
    template = catalog.report_template(_root(project_dir, requirement))
    problems = template_problems(project_dir, requirement, override, template)
    if problems:
        raise SpecError("\n".join(problems))
    return template


def template_problems(project_dir: Path | None, requirement: str | None, override: dict | None = None, template: dict | None = None) -> list[str]:
    root = _root(project_dir, requirement)
    folder = catalog.report_template_dir(root)
    template = template if template is not None else catalog.report_template(root)
    return [f"{folder / f'{kind}.yaml'}: {message}" for kind, message in theme.template_problems(template, override)]


def report_template_file(project_dir: Path | None, requirement: str | None, kind: str) -> Path:
    return catalog.report_template_dir(_root(project_dir, requirement)) / f"{kind}.yaml"


def rules(project_dir: Path, requirement: str | None = None) -> dict:
    return report_template(project_dir, requirement)["rules"]


def report_template_here() -> dict:
    return report_template(None)


def visuals(project_dir: Path | None = None, requirement: str | None = None) -> dict:
    return report_template(project_dir, requirement)["visuals"]


def _root(project_dir: Path | None, requirement: str | None) -> Path:
    return catalog.root_of(project_dir, requirement) if project_dir is not None else catalog.resolve(None, Path.cwd())
