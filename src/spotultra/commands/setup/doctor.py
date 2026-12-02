import json
from importlib import metadata
from pathlib import Path

from ... import config, datafiles
from ...core.catalog import layout as catalog_layout
from ...core.catalog import roots
from ...errors import SpotUltraError
from ...exchange import client, layout, outcomes

PROBE_RUN = "spotultra-doctor-connectivity-check-no-such-run"
PROBE_STATUS = "run_unknown"


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_SETUP)["doctor"]


def _state(name: str) -> str:
    return str(_texts()["states"][name])


def _passed(**details) -> dict:
    return {"state": _state("pass"), **details}


def _failed(problem: str, **details) -> dict:
    return {"state": _state("fail"), **details, "problem": problem}


def _skipped() -> dict:
    return {"state": _state("skipped"), "problem": _texts()["skipped"]}


def _version() -> str | None:
    try:
        return metadata.version("spotultra")
    except metadata.PackageNotFoundError:
        return None


def _data_folder(settings: Path) -> tuple[dict, Path | None]:
    try:
        folder = roots.data_folder()
    except SpotUltraError as error:
        return _failed(str(error), settings=str(settings)), None
    if not folder.is_dir():
        return _failed(_texts()["data_root_missing"].format(path=folder), path=str(folder), settings=str(settings)), None
    return _passed(path=str(folder), settings=str(settings)), folder


def _catalog() -> dict:
    try:
        root = roots.catalog_root()
    except SpotUltraError as error:
        return _failed(str(error))
    return _passed(path=str(root))


def _tenant(folder: Path) -> dict:
    if roots.tenant(required=False) is not None:
        return _passed(recorded=True)
    path = folder / str(config.section(catalog_layout.MCP_SECTION)[catalog_layout.TENANT_FILE_KEY])
    return _failed(_texts()["no_tenant"].format(path=path), recorded=False)


def _probe() -> dict:
    controls = layout.tools()["controls"]
    subject = layout.preview_subject(Path()).value
    arguments = {controls["subject"]: subject, controls["run_id"]: PROBE_RUN, controls["step"]: 1, controls["hold_seconds"]: 1}
    try:
        reply = client.connect().call(layout.status_tool("workspace"), arguments)
    except SpotUltraError as error:
        return _failed(str(error), reachable=False)
    if outcomes.is_error(reply, PROBE_STATUS):
        return _passed(reachable=True)
    return _failed(_texts()["mcp_unexpected"].format(reply=json.dumps(reply, ensure_ascii=False, default=str)), reachable=True)


def run() -> dict:
    texts = _texts()
    data_folder, folder = _data_folder(config.installed())
    checks = {"data_folder": data_folder}
    if folder is None:
        checks.update(catalog=_skipped(), tenant=_skipped(), mcp=_skipped())
    else:
        checks.update(catalog=_catalog(), tenant=_tenant(folder), mcp=_probe())
    ready = all(check["state"] == _state("pass") for check in checks.values())
    result = {"version": _version(), "ready": ready, "checks": checks}
    if ready:
        result[layout.names()["result"]["next"]] = texts["ready"]
    else:
        result[layout.names()["result"]["stopped"]] = texts["stopped"]
    return result


def register(command) -> None:
    command("doctor", project=False, logged=False)


def invoke(args):
    return run()
