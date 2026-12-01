from .. import config, datafiles
from ..errors import ProjectError


def render(patterns: dict, kind: str, name: str, requirement: str | None = None) -> str:
    pattern = patterns[kind]
    try:
        return pattern.format(name=name, requirement=requirement or "").strip()
    except (KeyError, IndexError) as e:
        raise ProjectError(_texts()["unknown_placeholder"].format(kind=kind, pattern=pattern, error=e)) from None


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_CORE)["naming"]
