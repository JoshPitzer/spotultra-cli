import base64
import hashlib
import json
from copy import deepcopy
from pathlib import Path

ITEM_TYPES = {"SemanticModel": "SemanticModel", "Report": "Report"}


def identify(folder: Path) -> tuple[str, str]:
    stem, _, suffix = Path(folder).name.rpartition(".")
    if suffix not in ITEM_TYPES or not stem:
        raise ValueError(f"{folder}: expected <Name>.SemanticModel or <Name>.Report")
    return ITEM_TYPES[suffix], stem


def parts(folder: Path) -> list[dict]:
    root = Path(folder)
    out = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not any(seg.startswith(".") for seg in rel.split("/")):
            out.append({"path": rel, "payload": base64.b64encode(p.read_bytes()).decode(), "payloadType": "InlineBase64"})
    return out


def digest(parts: list[dict]) -> str:
    ordered = sorted((p["path"], p["payload"]) for p in parts)
    return hashlib.sha256(json.dumps(ordered).encode()).hexdigest()


def bind_for_service(parts: list[dict], model_id: str) -> list[dict]:
    if not isinstance(model_id, str) or not model_id.strip() or any(char in model_id for char in ";=\r\n"):
        raise ValueError("report publication requires an explicit semantic model ID")
    out = []
    found = False
    for source in parts:
        part = deepcopy(source)
        if part["path"] == "definition.pbir":
            found = True
            pbir = json.loads(base64.b64decode(part["payload"]))
            pbir["datasetReference"] = {"byConnection": {"connectionString": f"semanticmodelid={model_id.strip()}"}}
            part = {**part, "payload": base64.b64encode(json.dumps(pbir, indent=2).encode()).decode()}
        out.append(part)
    if not found:
        raise ValueError("report publication requires definition.pbir")
    return out
