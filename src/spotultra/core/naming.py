from pathlib import Path

from ..errors import ProjectError
from .catalog import layout as catalog_layout
from .catalog import naming as catalog_naming
from .catalog import roots as catalog_roots

KINDS = catalog_layout.NAMING_KINDS


def governed(project_dir: Path, requirement: str | None = None) -> Path:
    return catalog_roots.root_of(project_dir, requirement)


def convention(project_dir: Path, requirement: str | None = None) -> tuple[dict, Path]:
    root = governed(project_dir, requirement)
    return catalog_naming.naming(root), root


def render(patterns: dict, kind: str, name: str, requirement: str | None = None) -> str:
    pattern = patterns[kind]
    try:
        return pattern.format(name=name, requirement=requirement or "").strip()
    except (KeyError, IndexError) as e:
        raise ProjectError(f"naming convention {kind}: {pattern!r} uses an unknown placeholder {e}; placeholders: {{name}}, {{requirement}}") from None


def item(kind: str, project_dir: Path, name: str, requirement: str | None = None) -> str:
    patterns, _ = convention(project_dir, requirement)
    return render(patterns, kind, name, requirement)


def mismatch(root: Path, kind: str, path: Path, given: str, expected: str) -> str:
    pattern = catalog_naming.naming(root)[kind]
    return (
        f"{path}: name '{given}' does not follow the catalog's naming convention ({kind}: '{pattern}' in {catalog_naming.naming_path(root)}); "
        f"expected '{expected}'. Change the name, or change the convention in that file"
    )
