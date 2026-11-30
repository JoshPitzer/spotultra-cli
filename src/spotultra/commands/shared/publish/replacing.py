from .... import config
from ....core.catalog.layout import NAMING_KINDS
from ....core.project import is_guid
from ....errors import ProjectError
from ....exchange import instructions, layout


def replacements(given: list[str] | None, allowed: tuple[str, ...] = NAMING_KINDS) -> dict:
    found = {}
    for value in given or []:
        key, sep, guid = str(value).partition(layout.names()["replace_separator"])
        if not sep or key not in allowed or key in found or not is_guid(guid.strip()):
            raise ProjectError(instructions.text("replace_kinds", value=value, keys=config.listed(allowed)))
        found[key] = guid.strip()
    return found
