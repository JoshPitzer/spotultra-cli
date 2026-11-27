from pathlib import Path

from ...core import naming
from ...core.catalog import naming as catalog_naming
from ...core.catalog import roots
from ...core.project import Project


def root(project: Project) -> Path:
    return project.catalog or roots.catalog_root()


def item(kind: str, catalog: Path, name: str, requirement: str | None = None) -> str:
    return naming.render(catalog_naming.naming(catalog), kind, name, requirement)
