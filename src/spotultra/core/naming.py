from pathlib import Path

from ..errors import ProjectError
from . import catalog

KINDS = catalog.NAMING_KINDS
PLAIN_OUTSIDE_CATALOG = ("semantic_model", "report")


def governed(project_dir: Path, requirement: str | None = None) -> Path | None:
    return catalog.root_for(project_dir, requirement)


def convention(project_dir: Path, requirement: str | None = None) -> tuple[dict, Path | None]:
    root = governed(project_dir, requirement)
    return catalog.naming(root), root


def render(patterns: dict, kind: str, name: str, requirement: str | None = None) -> str:
    pattern = patterns[kind]
    try:
        return pattern.format(name=name, requirement=requirement or "").strip()
    except (KeyError, IndexError) as e:
        raise ProjectError(f"naming convention {kind}: {pattern!r} uses an unknown placeholder {e}; placeholders: {{name}}, {{requirement}}") from None


def item(kind: str, project_dir: Path, name: str, requirement: str | None = None) -> str:
    patterns, root = convention(project_dir, requirement)
    if root is None and kind in PLAIN_OUTSIDE_CATALOG:
        return name
    return render(patterns, kind, name, requirement)


def source(root: Path) -> str:
    path = root / catalog.NAMING_FILE
    return str(path) if path.is_file() else f"SpotUltra's default; create {path} to change it"


def mismatch(root: Path, kind: str, path: Path, given: str, expected: str) -> str:
    pattern = catalog.naming(root)[kind]
    return (
        f"{path}: name '{given}' does not follow the catalog's naming convention ({kind}: '{pattern}', from {source(root)}); "
        f"expected '{expected}'. Change the name, or change the convention"
    )
