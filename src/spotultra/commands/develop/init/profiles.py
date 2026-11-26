import re
from pathlib import Path

from .... import config, datafiles
from ....core import connection, datasource, library
from ....core import project as project_spec
from ....core.catalog import mapping as catalog_mapping
from ....core.catalog import roots as catalog_roots
from ....core.project import PROJECT_FILE
from ....errors import ProjectError, SpotUltraError
from ....exchange import layout


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["init"]


def names(root: Path, data_sources: list[str]) -> dict[str, str]:
    naming = layout.names()["source_naming"]
    found: dict[str, str] = {}
    for ds in data_sources:
        name = naming["joined"].join(re.findall(naming["words"], str(datasource.label(root, ds))))
        name = name if name[:1].isalpha() else naming["lead"] + name
        base, n = name, naming["first_again"]
        while name in found:
            name, n = naming["again"].format(name=base, n=n), n + 1
        found[name] = ds
    return found


def derived(root: Path, name: str, data_source: str) -> tuple[dict, str | None]:
    usable = _usable(root, data_source)
    profiled = [cid for cid in usable if connection.profiled(root, cid)]
    words = {"data_source": datasource.label(root, data_source), "connections": config.listed(usable) or _texts()["no_connections"], "name": name}
    if len(profiled) > 1:
        raise ProjectError(_texts()["source_profiles"].format(**words))
    profile = connection.profile(root, profiled[0]) if profiled else {}
    record, keys = layout.names()["connection_record"], library.spec_keys()[PROJECT_FILE]
    if record["source"] in profile:
        return project_spec.given_source(profile[record["source"]]), profiled[0]
    if record["template"] in profile:
        params = {k: str(v) for k, v in (profile.get(record["params"]) or {}).items()}
        return {keys["template"]: profile[record["template"]], keys["params"]: params}, profiled[0]
    raise ProjectError(_texts()["source_unprofiled"].format(**words))


def reaching(root: Path, data_source: str) -> str | None:
    usable = _usable(root, data_source)
    profiled = [cid for cid in usable if connection.profiled(root, cid)]
    return profiled[0] if len(profiled) == 1 else (usable[0] if len(usable) == 1 else None)


def entry(root: Path, connection_id: str) -> dict | None:
    kind, path = connection.stored_details(root, connection_id)
    keys = library.spec_keys()[PROJECT_FILE]
    return {keys["connection_type"]: kind, keys["connection_path"]: path, keys["connection_guid"]: connection_id} if kind and path else None


def _usable(root: Path, data_source: str) -> list[str]:
    try:
        return catalog_mapping.usable_connections(root, data_source, catalog_roots.tenant())
    except SpotUltraError:
        return []
