from pathlib import Path

from .. import config, datafiles
from ..errors import ProjectError


def render(patterns: dict, kind: str, name: str, requirement: str | None = None) -> str:
    pattern = patterns[kind]
    try:
        return pattern.format(name=name, requirement=requirement or "").strip()
    except (KeyError, IndexError) as e:
        raise ProjectError(_texts()["unknown_placeholder"].format(kind=kind, pattern=pattern, error=e)) from None


def mismatch(patterns: dict, convention_path: Path, kind: str, path: Path, given: str, expected: str) -> str:
    pattern = patterns[kind]
    return _texts()["mismatch"].format(path=path, given=given, kind=kind, pattern=pattern, file=convention_path, expected=expected)


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_CORE)["naming"]
