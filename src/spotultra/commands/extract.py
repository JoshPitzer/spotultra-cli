import hashlib
import json
import shutil
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from pathlib import Path

from ..core import pbip
from ..errors import ProjectError, ServiceError, SpotUltraError
from ..service import fabric, powerbi
from . import state, summarize

FORMATS = {"SemanticModel": "TMDL", "Report": None}
LABELS = {"Report": "report", "SemanticModel": "semantic_model"}
FORMAT_LABELS = {"Report": "report_format", "SemanticModel": "model_format"}
MAPPING = "mapping.json"


def run(source: str, workspace: str, out: str, keep: bool = False, force: bool = False, parallel: int = 4, log: Callable[[str], None] = print) -> dict:
    if parallel < 1:
        raise ProjectError("--parallel must be at least 1")
    started = time.monotonic()
    files = sources(Path(source).expanduser().resolve())
    root = Path(out).expanduser().resolve()
    mapping = read_mapping(root)
    workspace_id = fabric.workspace_id(workspace)
    planned = plan(files, root, mapping, force)
    outcomes = {pbix: outcome for pbix, _, outcome in planned if outcome}
    refused = {pbix: outcome for pbix, outcome in outcomes.items() if outcome["status"] == "failed"}
    for pbix, outcome in refused.items():
        mapping[str(pbix)] = _entry(mapping.get(str(pbix)), outcome)
    if refused:
        write_mapping(root, mapping)
    todo = [(pbix, digest) for pbix, digest, outcome in planned if not outcome]
    with ThreadPoolExecutor(parallel) as pool:
        futures = {pool.submit(copy_context().run, convert, pbix, digest, root, workspace_id, keep): pbix for pbix, digest in todo}
        for done, future in enumerate(as_completed(futures), 1):
            pbix, outcome = futures[future], future.result()
            outcomes[pbix] = outcome
            mapping[str(pbix)] = _entry(mapping.get(str(pbix)), outcome)
            write_mapping(root, mapping)
            log(f"[{done}/{len(todo)}] {pbix.stem}: {_line(outcome)}")
    counts = {status: sum(o["status"] == status for o in outcomes.values()) for status in ("extracted", "current", "failed")}
    failures = [{"source": pbix.name, "error": o["error"]} for pbix, o in sorted(outcomes.items()) if o["status"] == "failed"]
    result = {"mapping": str(root / MAPPING), "files": len(files), **counts, "seconds": round(time.monotonic() - started)}
    if counts["extracted"]:
        result["index"] = summarize.run(root, mapping)["index"]
    if failures:
        result.update(failures=failures, stopped=f"{len(failures)} of {len(files)} files failed")
    return result


def summaries(out: str) -> dict:
    root = Path(out).expanduser().resolve()
    if not (root / MAPPING).exists():
        raise ProjectError(f"no {MAPPING} in {root}; run `spotultra extract` into it first")
    return summarize.run(root, read_mapping(root))


def sources(origin: Path) -> list[Path]:
    if origin.is_file() and origin.suffix.lower() == ".pbix":
        return [origin]
    if origin.is_dir():
        found = sorted(p for p in origin.rglob("*.[pP][bB][iI][xX]") if p.is_file() and not any(s.startswith(".") for s in p.relative_to(origin).parts))
        if found:
            return found
    raise ProjectError(f"no .pbix file at {origin}")


def plan(files: list[Path], root: Path, mapping: dict[str, dict], force: bool) -> list[tuple[Path, str, dict | None]]:
    claimed = {entry["conversion"]: source for source, entry in mapping.items() if "conversion" in entry}
    planned = []
    for pbix in files:
        name, known = pbix.stem, mapping.get(str(pbix)) or {}
        digest = hashlib.sha256(pbix.read_bytes()).hexdigest()
        owner = claimed.setdefault(name, str(pbix))
        if not force and _current(root, known, digest):
            outcome = {**known, "status": "current"}
        elif owner != str(pbix):
            outcome = {"status": "failed", "conversion": name, "error": f"conversion folder '{name}' already holds {owner}; rename one of the files"}
        elif (root / name).exists() and "conversion" not in known and not force:
            outcome = {"status": "failed", "conversion": name, "error": f"{root / name} exists and is not in {MAPPING}; pass --force to replace it"}
        else:
            outcome = None
        planned.append((pbix, digest, outcome))
    return planned


def convert(pbix: Path, digest: str, root: Path, workspace_id: str, keep: bool = False) -> dict:
    name, started = pbix.stem, time.monotonic()
    try:
        imported = powerbi.import_file(workspace_id, name, pbix.read_bytes())
    except (SpotUltraError, OSError) as e:
        return {"status": "failed", "conversion": name, "error": str(e)}
    items = {"Report": [r["id"] for r in imported.get("reports") or []], "SemanticModel": [d["id"] for d in imported.get("datasets") or []]}
    try:
        saved = {"status": "extracted", **_save(workspace_id, items, root, name)}
    except (SpotUltraError, OSError) as e:
        saved = {"status": "failed", "error": str(e)}
    leftover = [] if keep else _remove(workspace_id, items)
    removal = {"kept": {kind: ids for kind, ids in items.items() if ids}} if keep else {"removed": not leftover, **({"leftover": leftover} if leftover else {})}
    timing = {"seconds": round(time.monotonic() - started, 1), "extracted_at": state.now()}
    return {"conversion": name, **saved, **timing, "sha256": digest, "workspace_id": workspace_id, "items": items, **removal}


def _line(outcome: dict) -> str:
    if outcome["status"] == "failed":
        return "failed: " + outcome["error"].splitlines()[0][:200]
    counts = "/".join(f"{outcome[k]}{k[0]}" for k in ("pages", "visuals", "tables") if k in outcome)
    return f"extracted {outcome.get('report_format')} {counts} {outcome['seconds']}s" + ("" if outcome.get("removed", True) else " leftover in workspace")


def _current(root: Path, known: dict, digest: str) -> bool:
    located = [known[label] for label in LABELS.values() if label in known]
    return known.get("status") == "extracted" and known.get("sha256") == digest and all((root / path).is_dir() for path in located)


def _entry(previous: dict | None, outcome: dict) -> dict:
    if outcome["status"] == "failed" and previous and previous.get("status") == "extracted":
        return {**previous, "last_error": outcome["error"]}
    return outcome


def _save(workspace_id: str, items: dict[str, list[str]], root: Path, name: str) -> dict:
    if not items["Report"]:
        raise ServiceError(f"importing '{name}' produced no report")
    with ThreadPoolExecutor(2) as pool:
        pending = {kind: pool.submit(copy_context().run, fabric.definition, workspace_id, kind, ids[0], FORMATS[kind]) for kind, ids in items.items() if ids}
        definitions = {kind: future.result() for kind, future in pending.items()}
    parts = {kind: definition["parts"] for kind, definition in definitions.items()}
    staging = root / f".{name}.staging"
    try:
        if "SemanticModel" in parts:
            parts["Report"] = pbip.bind_by_path(parts["Report"], f"{name}.SemanticModel")
        outline = {k: v for item_parts in parts.values() for k, v in pbip.outline(item_parts).items()}
        shutil.rmtree(staging, ignore_errors=True)
        for kind, item_parts in parts.items():
            pbip.write(staging / f"{name}.{kind}", item_parts)
    except ValueError as e:
        shutil.rmtree(staging, ignore_errors=True)
        raise ServiceError(f"{name}: {e}") from None
    shutil.rmtree(root / name, ignore_errors=True)
    staging.rename(root / name)
    located = {LABELS[kind]: f"{name}/{name}.{kind}" for kind in parts}
    formats = {FORMAT_LABELS[kind]: definition.get("format") or FORMATS[kind] or "unknown" for kind, definition in definitions.items()}
    return {**located, **formats, **outline}


def _remove(workspace_id: str, items: dict[str, list[str]]) -> list[str]:
    leftover = []
    for kind, delete in (("Report", powerbi.delete_report), ("SemanticModel", powerbi.delete_model)):
        for item_id in items.get(kind, []):
            try:
                delete(workspace_id, item_id)
            except SpotUltraError as e:
                leftover.append(f"{kind} {item_id}: {e}")
    return leftover


def read_mapping(root: Path) -> dict[str, dict]:
    path = root / MAPPING
    if not path.exists():
        return {}
    try:
        entries = json.loads(path.read_text()).get("conversions")
    except (ValueError, AttributeError):
        entries = None
    if not isinstance(entries, list) or not all(isinstance(e, dict) and isinstance(e.get("source"), str) for e in entries):
        raise ProjectError(f"{path} is not a conversion mapping; fix it or move it away")
    return {e["source"]: {k: v for k, v in e.items() if k != "source"} for e in entries}


def write_mapping(root: Path, mapping: dict[str, dict]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    entries = sorted(({"source": source, **entry} for source, entry in mapping.items()), key=lambda e: (e.get("conversion", ""), e["source"]))
    pending = root / f".{MAPPING}.pending"
    pending.write_text(json.dumps({"conversions": entries}, indent=1) + "\n")
    pending.replace(root / MAPPING)
