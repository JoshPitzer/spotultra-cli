from pathlib import Path

from ... import config
from ...errors import ProjectError, SpecError
from .. import storage
from . import files, names, validate


def proven(root: Path, connection_type: str, run_settings: dict) -> dict:
    manifest, keys = names.manifest_keys(), names.result_keys()
    path = files.manifest_path(files.user_folder(root))
    data = files.read(path)
    connectors = files.connectors_in(path, data)
    entry = connectors.get(connection_type)
    if not isinstance(entry, dict):
        raise ProjectError(names.messages()["no_entry"].format(manifest=path, name=connection_type, names=names.listed(connectors)))
    problems = validate.entry_problems(root, path, connection_type, entry)
    name = entry.get(manifest["source"])
    if isinstance(name, str):
        problems += validate.source(root, name, run_settings)[1]
    if problems:
        raise SpecError(config.listed(problems))
    entry[manifest["proven"]] = True
    entry[manifest["proven_utc"]] = config.now()
    storage.atomic_json(path, data)
    return {keys["connection_type"]: connection_type, keys["file"]: name, keys["proven"]: True, manifest["proven_utc"]: entry[manifest["proven_utc"]]}
