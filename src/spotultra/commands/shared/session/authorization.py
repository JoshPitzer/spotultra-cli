from pathlib import Path

from .... import config
from ....core import project, requirement
from ....core.catalog import roots as catalog_roots
from ....errors import ProjectError
from .project_records import project_record, record_keys, write_project_record


class Authorized:
    def __init__(self, read, write):
        self._read, self._write = read, write

    def held(self, workspace: str) -> bool:
        return (self._read() or {}).get(record_keys()["authorized_workspace"]) == workspace

    def record(self, workspace: str) -> None:
        keys = record_keys()
        self._write({keys["authorized_utc"]: config.now(), keys["authorized_workspace"]: workspace})


class RequirementAuthorized:
    def __init__(self, home: Path):
        self.home = home

    def held(self, workspace: str) -> bool:
        return requirement.authorized(self.home, workspace)

    def record(self, workspace: str) -> None:
        requirement.authorize(self.home, workspace)


class Unheld:
    def held(self, workspace: str) -> bool:
        return False

    def record(self, workspace: str) -> None:
        return None


def _requirement_home(found: project.Project) -> Path | None:
    if not found.requirement:
        return None
    try:
        return requirement.locate(catalog_roots.catalog_root(), found.requirement)
    except ProjectError:
        return None


def project_authorization(found: project.Project) -> Authorized | RequirementAuthorized:
    home = _requirement_home(found)
    if home is not None:
        return RequirementAuthorized(home)

    def write(values: dict) -> None:
        write_project_record(found.home, found.guid, found.kind, found.dir, {**(project_record(found.home) or {}), **values})

    return Authorized(lambda: project_record(found.home), write)
