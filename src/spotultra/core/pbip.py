import base64
import hashlib
import json
from copy import deepcopy
from pathlib import Path

from .. import config

LAYOUT_PATH = ("exchange", "layout.yaml")
KINDS_PATH = ("exchange", "kinds.yaml")
PBIR_PATH = ("formats", "pbir.yaml")
MESSAGES_PATH = ("messages", "core", "core.yaml")


def identify(folder: Path) -> tuple[str, str]:
    types = {kind: kind for kind in config.data(*KINDS_PATH).values()}
    stem, _, suffix = Path(folder).name.rpartition(".")
    if suffix not in types or not stem:
        raise ValueError(_texts()["not_item"].format(folder=folder))
    return types[suffix], stem


def parts(folder: Path) -> list[dict]:
    keys = _keys()
    root = Path(folder)
    out = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not any(seg.startswith(".") for seg in rel.split("/")):
            out.append({keys["path"]: rel, keys["payload"]: base64.b64encode(p.read_bytes()).decode(), keys["payload_type"]: keys["inline"]})
    return out


def digest(parts: list[dict]) -> str:
    keys = _keys()
    ordered = sorted((p[keys["path"]], p[keys["payload"]]) for p in parts)
    return hashlib.sha256(json.dumps(ordered).encode()).hexdigest()


def bind_for_service(parts: list[dict], model_id: str) -> list[dict]:
    texts = _texts()
    if not isinstance(model_id, str) or not model_id.strip() or any(char in model_id for char in ";=\r\n"):
        raise ValueError(texts["no_model"])
    keys, pbir = _keys(), config.data(*PBIR_PATH)
    names = pbir["definition"]
    out = []
    found = False
    for source in parts:
        part = deepcopy(source)
        if part[keys["path"]] == pbir["files"]["definition"]:
            found = True
            definition = json.loads(base64.b64decode(part[keys["payload"]]))
            definition[names["dataset_reference"]] = {names["by_connection"]: {names["connection_string"]: f"semanticmodelid={model_id.strip()}"}}
            part = {**part, keys["payload"]: base64.b64encode(json.dumps(definition, indent=2).encode()).decode()}
        out.append(part)
    if not found:
        raise ValueError(texts["no_definition"])
    return out


def _keys() -> dict:
    return config.data(*LAYOUT_PATH)["definition_part"]


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["pbip"]
