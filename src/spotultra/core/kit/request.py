from .. import library
from . import names


def run_id(connection_id: str, step: str) -> str:
    return names.route()["passes"][step].format(connection=connection_id)


def lakehouse_path(workspace: str, lakehouse: str, relative: str) -> str:
    place = names.route()["lakehouse"]
    return place["root"].format(workspace=workspace, lakehouse=lakehouse) + place["separator"] + relative


def request_file(kit_run: str) -> str:
    return names.route()["lakehouse"]["request"].format(run_id=kit_run)


def result_file(kit_run: str) -> str:
    return names.route()["lakehouse"]["result"].format(run_id=kit_run)


def body(kit_run: str, workspace: str, lakehouse: str, source: str, read: str, run_settings: dict, size_only: bool) -> dict:
    rules = names.route()
    keys, chosen, probe = rules["request"], rules["settings"], library.probe()
    return {
        keys["run_id"]: kit_run,
        keys["lakehouse"]: {keys["workspace_id"]: workspace, keys["lakehouse_id"]: lakehouse},
        keys["sources"]: [{keys["name"]: source, keys["path"]: read, keys["expand"]: True}],
        keys["datasets"]: {keys["delta_marker"]: probe["delta_marker"], keys["delta_format"]: probe["delta_format"], keys["formats"]: probe["formats"]},
        keys["budget"]: {**run_settings[chosen["budget"]], keys["size_only"]: size_only},
        keys["options"]: dict(run_settings[chosen["options"]]),
        keys["joins"]: [],
    }
