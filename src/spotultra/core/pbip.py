import base64
import hashlib
import json
from copy import deepcopy
from pathlib import Path, PurePosixPath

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


def write(folder: Path, parts: list[dict]) -> list[str]:
    planned = []
    for part in parts:
        rel = PurePosixPath(part["path"])
        if not rel.parts or rel.is_absolute() or ".." in rel.parts or "\\" in part["path"]:
            raise ValueError(f"unsafe definition part path: {part['path']}")
        if part.get("payloadType", "InlineBase64") != "InlineBase64":
            raise ValueError(f"{part['path']}: unsupported payload type {part['payloadType']}")
        if not any(seg.startswith(".") for seg in rel.parts):
            planned.append((rel, base64.b64decode(part["payload"])))
    root = Path(folder)
    for rel, data in planned:
        target = root.joinpath(*rel.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return sorted(rel.as_posix() for rel, _ in planned)


def bind_by_path(parts: list[dict], model_folder: str) -> list[dict]:
    out = []
    for part in parts:
        if part["path"] == "definition.pbir":
            pbir = json.loads(base64.b64decode(part["payload"]))
            pbir["datasetReference"] = {"byPath": {"path": f"../{model_folder}"}}
            part = {**part, "payload": base64.b64encode(json.dumps(pbir, indent=2).encode()).decode()}
        out.append(part)
    return out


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


def outline(parts: list[dict]) -> dict:
    paths = [p["path"] for p in parts]
    if "definition.pbism" in paths:
        return {"tables": sum(1 for p in paths if p.startswith("definition/tables/") and p.endswith(".tmdl"))}
    legacy = next((p for p in parts if p["path"] == "report.json"), None)
    if legacy:
        sections = json.loads(base64.b64decode(legacy["payload"])).get("sections") or []
        return {"pages": len(sections), "visuals": sum(len(s.get("visualContainers") or []) for s in sections)}
    return {
        "pages": sum(1 for p in paths if p.startswith("definition/pages/") and p.endswith("/page.json")),
        "visuals": sum(1 for p in paths if p.startswith("definition/pages/") and p.endswith("/visual.json")),
    }
