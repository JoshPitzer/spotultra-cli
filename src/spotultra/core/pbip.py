import base64
import hashlib
import json
from copy import deepcopy
from pathlib import Path

from .. import config, datafiles


def identify(folder: Path) -> tuple[str, str]:
    types = {kind: kind for kind in config.data(*datafiles.EXCHANGE_KINDS).values()}
    stem, _, suffix = Path(folder).name.rpartition(".")
    if suffix not in types or not stem:
        raise ValueError(_texts()["not_item"].format(folder=folder))
    return types[suffix], stem


def definition_part(path: str, data: bytes) -> dict:
    keys = _keys()
    return {keys["path"]: path, keys["payload"]: base64.b64encode(data).decode(), keys["payload_type"]: keys["inline"]}


def parts(folder: Path) -> list[dict]:
    root = Path(folder)
    out = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not any(seg.startswith(".") for seg in rel.split("/")):
            out.append(definition_part(rel, p.read_bytes()))
    return out


def digest(parts: list[dict]) -> str:
    keys = _keys()
    ordered = sorted((p[keys["path"]], p[keys["payload"]]) for p in parts)
    return hashlib.sha256(json.dumps(ordered).encode()).hexdigest()


def bind_for_service(parts: list[dict], model_id: str) -> list[dict]:
    texts = _texts()
    pbir = config.data(*datafiles.FORMATS_PBIR)
    binding = pbir["definition_values"]
    if not isinstance(model_id, str) or not model_id.strip() or any(char in model_id for char in binding["model_id_forbidden"]):
        raise ValueError(texts["no_model"])
    keys = _keys()
    names = pbir["definition"]
    out = []
    found = False
    for source in parts:
        part = deepcopy(source)
        if part[keys["path"]] == pbir["files"]["definition"]:
            found = True
            definition = json.loads(base64.b64decode(part[keys["payload"]]))
            definition[names["dataset_reference"]] = {
                names["by_connection"]: {names["connection_string"]: binding["service_connection_string"].format(model_id=model_id.strip())}
            }
            part = {**part, keys["payload"]: base64.b64encode(json.dumps(definition, indent=2).encode()).decode()}
        out.append(part)
    if not found:
        raise ValueError(texts["no_definition"])
    return out


def _keys() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["definition_part"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_CORE)["pbip"]
