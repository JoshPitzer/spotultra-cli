from pathlib import Path

from ... import config
from ...errors import ProjectError, SpecError
from .. import storage
from . import files, names, validate


def proven(root: Path, kind: str) -> dict:
    manifest, keys = names.manifest_keys(), names.result_keys()
    folder = files.user_folder(root)
    path = files.manifest_path(folder)
    data = files.read(path)
    connectors = files.connectors(folder)
    entry = connectors.get(kind)
    if not isinstance(entry, dict):
        raise ProjectError(names.messages()["no_entry"].format(manifest=path, name=kind, names=names.listed(connectors)))
    problems = validate.entry_problems(root, path, kind, entry)
    name = entry.get(manifest["source"])
    if isinstance(name, str):
        problems += validate.source(root, name)[1]
    if problems:
        raise SpecError(config.listed(problems))
    entry[manifest["proven"]] = True
    entry[manifest["proven_utc"]] = config.now()
    data[manifest["connectors"]] = connectors
    storage.atomic_json(path, data)
    return {keys["connection_type"]: kind, keys["file"]: name, keys["proven"]: True, manifest["proven_utc"]: entry[manifest["proven_utc"]]}
