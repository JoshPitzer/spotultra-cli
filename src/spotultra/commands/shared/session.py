import json
import math
import sys
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from ... import config
from ...core import project
from ...core.catalog import layout as catalog_layout
from ...core.catalog import roots as catalog_roots
from ...core.project import PROJECT_FILE, WORK_DIR
from ...errors import ProjectError
from ...service import auth


def open_project(path: str | Path) -> project.Project:
    return project.load(path)


def progress(line: str) -> None:
    print(line, file=sys.stderr)


def catalog_context(chosen: project.Project | str | Path | None = None):
    if isinstance(chosen, project.Project):
        root = catalog_roots.root_of(chosen.dir)
    elif chosen is None or str(chosen) == ".":
        root = catalog_roots.resolve(None, Path.cwd(), required=False, remember=False)
    else:
        selected = Path(chosen).expanduser().resolve()
        if (selected / PROJECT_FILE).is_file():
            root = catalog_roots.root_of(selected)
        elif (selected / catalog_layout.SCAFFOLD_FILE).is_file():
            root = selected
        else:
            raise ProjectError(f"{selected / PROJECT_FILE} not found")
    selected = catalog_tenant(root) if root else auth.default_tenant()
    return config.scope({"tenant": {"id": selected}}) if root or selected else nullcontext()


def catalog_tenant(root: Path) -> str | None:
    value = catalog_roots.read(root).get("tenant_id")
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ProjectError(f"{root / catalog_layout.SCAFFOLD_FILE}: tenant_id must name a tenant; `spotultra auth tenant <tenant-id>` sets it")
    return value.strip()


RUN_LOG = "runlog.jsonl"
_current: dict = {}


def begin_run(project_dir: str | Path | None, command: str, argv: list[str], started: str) -> None:
    _current.clear()
    if project_dir and Path(project_dir, PROJECT_FILE).exists():
        _current.update(dir=str(Path(project_dir).resolve()), command=command, argv=argv, start=started)


def record_run(project_dir: str | Path | None, command: str, argv: list[str], started: str, ended: str, seconds: float, outcome: str, result=None) -> None:
    if not project_dir or not Path(project_dir, PROJECT_FILE).exists():
        return
    entry = {"command": command, "argv": argv, "start": started, "end": ended, "seconds": seconds, "outcome": outcome, "ids": _ids(result)}
    if isinstance(result, dict) and isinstance(result.get("stages"), dict):
        entry["stages"] = result["stages"]
    path = Path(project_dir) / WORK_DIR / RUN_LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(entry, default=str) + "\n")
    _current.clear()


def run_log(project_dir: str | Path, now: str | None = None, seconds: float | None = None, stages: dict | None = None) -> list[dict]:
    path = Path(project_dir) / WORK_DIR / RUN_LOG
    runs = [run for line in path.read_text().splitlines() if line.strip() for run in [_entry(line)] if run] if path.exists() else []
    if _current.get("dir") == str(Path(project_dir).resolve()) and now:
        current = {k: v for k, v in _current.items() if k != "dir"}
        runs.append({**current, "end": now, "seconds": seconds or 0.0, "outcome": "running (this run)", "ids": {}, **({"stages": stages} if stages else {})})
    return runs


def _entry(line: str) -> dict | None:
    try:
        run = json.loads(line)
    except ValueError:
        return None
    if not isinstance(run, dict) or not isinstance(run.get("command"), str) or not isinstance(run.get("outcome"), str):
        return None
    if not isinstance(run.get("argv"), list) or not all(isinstance(a, str) for a in run["argv"]):
        return None
    if not (_aware(run.get("start")) and _aware(run.get("end")) and _number(run.get("seconds"))):
        return None
    stages = run.get("stages", {})
    if not isinstance(stages, dict) or not all(_number(v) for v in stages.values()):
        return None
    return run


def _aware(text) -> bool:
    try:
        return isinstance(text, str) and datetime.fromisoformat(text.replace("Z", "+00:00")).tzinfo is not None
    except ValueError:
        return False


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _ids(result, prefix: str = "", depth: int = 0) -> dict:
    found = {}
    if isinstance(result, dict) and depth < 3:
        for k, v in result.items():
            if isinstance(v, str) and (k == "id" or k.endswith("_id")):
                found[f"{prefix}{k}"] = v
            elif isinstance(v, dict):
                found.update(_ids(v, f"{prefix}{k}.", depth + 1))
    return found


def current_start() -> str | None:
    return _current.get("start")
