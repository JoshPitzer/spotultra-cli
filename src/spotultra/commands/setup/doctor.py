import json
from pathlib import Path

from ... import __version__, config, datafiles
from ...core.catalog import layout as catalog_layout
from ...core.catalog import roots
from ...errors import SpotUltraError
from ...exchange import client, layout, outcomes


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_SETUP)["doctor"]


def _keys() -> dict:
    return layout.names()["doctor_report"]


def _state(name: str) -> str:
    return str(_texts()["states"][name])


def _passed(**details) -> dict:
    return {_keys()["state"]: _state("pass"), **details}


def _failed(problem: str, **details) -> dict:
    keys = _keys()
    return {keys["state"]: _state("fail"), **details, keys["problem"]: problem}


def _skipped() -> dict:
    keys = _keys()
    return {keys["state"]: _state("skipped"), keys["problem"]: _texts()["skipped"]}


def _data_folder(settings: Path) -> tuple[dict, Path | None]:
    keys = _keys()
    where = {keys["settings"]: str(settings)}
    try:
        folder = roots.data_folder()
    except SpotUltraError as error:
        return _failed(str(error), **where), None
    if not folder.is_dir():
        return _failed(_texts()["data_root_missing"].format(path=folder), **{keys["path"]: str(folder)}, **where), None
    return _passed(**{keys["path"]: str(folder)}, **where), folder


def _catalog() -> dict:
    try:
        root = roots.catalog_root()
    except SpotUltraError as error:
        return _failed(str(error))
    return _passed(**{_keys()["path"]: str(root)})


def _tenant(folder: Path) -> dict:
    recorded = _keys()["recorded"]
    if roots.tenant(required=False) is not None:
        return _passed(**{recorded: True})
    path = folder / str(config.section(catalog_layout.MCP_SECTION)[catalog_layout.TENANT_FILE_KEY])
    return _failed(_texts()["no_tenant"].format(path=path), **{recorded: False})


def _probe() -> dict:
    controls, probe, reachable = layout.tools()["controls"], _keys()["probe"], _keys()["reachable"]
    subject = layout.preview_subject(Path()).value
    arguments = {controls[name]: probe[name] for name in ("run_id", "step", "hold_seconds")} | {controls["subject"]: subject}
    try:
        reply = client.connect().call(layout.status_tool("workspace"), arguments)
    except SpotUltraError as error:
        return _failed(str(error), **{reachable: False})
    if outcomes.is_error(reply, layout.tools()["errors"]["run_unknown"]):
        return _passed(**{reachable: True})
    return _failed(_texts()["mcp_unexpected"].format(reply=json.dumps(reply, ensure_ascii=False, default=str)), **{reachable: True})


def run() -> dict:
    keys, texts = _keys(), _texts()
    names = keys["check_names"]
    data_folder, folder = _data_folder(config.installed())
    checks = {names["data_folder"]: data_folder}
    if folder is None:
        checks.update({names[name]: _skipped() for name in ("catalog", "tenant", "mcp")})
    else:
        checks.update({names["catalog"]: _catalog(), names["tenant"]: _tenant(folder), names["mcp"]: _probe()})
    ready = all(check[keys["state"]] == _state("pass") for check in checks.values())
    result = {keys["version"]: __version__, keys["ready"]: ready, keys["checks"]: checks}
    result[layout.names()["result"]["next" if ready else "stopped"]] = texts["ready" if ready else "stopped"]
    return result


def register(command) -> None:
    command("doctor", project=False, logged=False)


def invoke(args):
    return run()
