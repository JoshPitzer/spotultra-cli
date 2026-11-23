from pathlib import Path

from .. import config
from ..errors import ProjectError
from .catalog import layout as catalog_layout
from .catalog import naming as catalog_naming
from .catalog import roots as catalog_roots

KINDS = catalog_layout.NAMING_KINDS
MESSAGES_PATH = ("messages", "core", "core.yaml")


def governed(project_dir: Path, requirement: str | None = None) -> Path:
    return catalog_roots.catalog_root()


def convention(project_dir: Path, requirement: str | None = None) -> tuple[dict, Path]:
    root = governed(project_dir, requirement)
    return catalog_naming.naming(root), root


def render(patterns: dict, kind: str, name: str, requirement: str | None = None) -> str:
    pattern = patterns[kind]
    try:
        return pattern.format(name=name, requirement=requirement or "").strip()
    except (KeyError, IndexError) as e:
        raise ProjectError(_texts()["unknown_placeholder"].format(kind=kind, pattern=pattern, error=e)) from None


def item(kind: str, project_dir: Path, name: str, requirement: str | None = None) -> str:
    patterns, _ = convention(project_dir, requirement)
    return render(patterns, kind, name, requirement)


def mismatch(root: Path, kind: str, path: Path, given: str, expected: str) -> str:
    pattern = catalog_naming.naming(root)[kind]
    return _texts()["mismatch"].format(path=path, given=given, kind=kind, pattern=pattern, file=catalog_naming.naming_path(root), expected=expected)


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["naming"]
