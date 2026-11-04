from pathlib import Path

from . import catalog


def report_template(project_dir: Path, requirement: str | None = None) -> dict:
    return catalog.report_template(catalog.root_of(project_dir, requirement))


def report_template_file(project_dir: Path | None, requirement: str | None, kind: str) -> Path:
    root = catalog.root_of(project_dir, requirement) if project_dir is not None else catalog.resolve(None, Path.cwd())
    return catalog.report_template_dir(root) / f"{kind}.yaml"


def rules(project_dir: Path, requirement: str | None = None) -> dict:
    return report_template(project_dir, requirement)["rules"]


def report_template_here() -> dict:
    return catalog.report_template(catalog.resolve(None, Path.cwd()))


def visuals(project_dir: Path | None = None, requirement: str | None = None) -> dict:
    root = catalog.root_of(project_dir, requirement) if project_dir is not None else catalog.resolve(None, Path.cwd())
    return catalog.report_template(root)["visuals"]
