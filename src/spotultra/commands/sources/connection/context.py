from pathlib import Path

from ....core import datasource, library
from ....core.catalog import layout as catalog_layout
from ....core.project import PROJECT_FILE, is_guid
from ....errors import ProjectError
from ....exchange import instructions, layout


def workspace(given: str | None, stored: dict) -> str:
    record = layout.names()["connection_record"]
    option = instructions.option("workspace")
    chosen = given or (stored.get(record["profile"]) or {}).get(record["workspace"]) or (stored.get(record["probe"]) or {}).get(record["workspace"])
    what = layout.texts()["guid_things"]["workspace"]
    if not chosen:
        raise ProjectError(instructions.text("guid_missing", what=what, option=option))
    if not is_guid(str(chosen)):
        raise ProjectError(instructions.text("not_guid", where=option, key=option, value=chosen, what=what))
    return str(chosen)


def project_name(source_name: str | None, connection_id: str) -> str:
    names = layout.names()
    return names["connection_project_name"].format(source=source_name, connection=connection_id[: names["limits"]["short_id_chars"]])


def source_name(root: Path, stored: dict) -> str | None:
    names = layout.names()
    data_source = stored.get(names["connection_record"]["data_source"])
    source_home = root / catalog_layout.DATA_SOURCES_DIR / str(data_source)
    return datasource.record(source_home).get(names["data_source_record"]["name"]) if (source_home / datasource.RECORD_FILE).is_file() else data_source


def template_config(template: str, values: dict) -> dict:
    keys = library.spec_keys()[PROJECT_FILE]
    return {keys["template"]: template, keys["params"]: values}


def as_m(connection_id: str, workspace: str) -> str:
    return instructions.text("source_as_m", connection=connection_id, workspace=workspace)
