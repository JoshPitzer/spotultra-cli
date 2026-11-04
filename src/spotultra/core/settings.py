from pathlib import Path

from . import catalog


def report_template(project_dir: Path, requirement: str | None = None, name: str = catalog.DEFAULT_TEMPLATE) -> dict:
    return catalog.report_template(catalog.root_of(project_dir, requirement), name)


def rules(project_dir: Path, requirement: str | None = None) -> dict:
    return report_template(project_dir, requirement)["rules"]


def visuals(project_dir: Path | None = None, requirement: str | None = None) -> dict:
    root = catalog.root_of(project_dir, requirement) if project_dir is not None else catalog.resolve(None, Path.cwd())
    return catalog.report_template(root)["visuals"]
