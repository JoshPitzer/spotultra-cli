import json
from importlib.resources import files

from . import datafiles

_SHIPPED_MANIFEST = ("shipped", "manifest.json")


def directory(data_root):
    return data_root.joinpath(*datafiles.PROFILING_FOLDER)


def _connector(kind: str) -> dict:
    manifest = directory(files(__package__).joinpath(datafiles.PACKAGE_DATA_DIR)).joinpath(*_SHIPPED_MANIFEST)
    return json.loads(manifest.read_bytes())["connectors"][kind]


def connection_path(kind: str) -> str:
    return _connector(kind)["path"]


def copy_template(kind: str) -> dict:
    return _connector(kind)["slot"]
