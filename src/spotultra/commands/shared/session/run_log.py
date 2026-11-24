import json
import math
from contextvars import ContextVar
from pathlib import Path

from .... import config
from ....core import project
from ....core.project import PROJECT_FILE
from ....errors import ProjectError
from ....exchange import layout
from .opening import open_project
from .run_ids import result_ids

_current: ContextVar[dict | None] = ContextVar("spotultra_run", default=None)


def _work(project_dir: str | Path | None) -> Path | None:
    if not project_dir or not Path(project_dir, PROJECT_FILE).exists():
        return None
    try:
        return open_project(project_dir).work
    except ProjectError:
        return None


def begin_run(project_dir: str | Path | None, command: str, argv: list[str], started: str) -> None:
    _current.set(None)
    if _work(project_dir) is not None:
        keys = layout.names()["run_log"]
        _current.set({"dir": str(Path(project_dir).resolve()), keys["command"]: command, keys["argv"]: argv, keys["start"]: started})


def record_run(project_dir: str | Path | None, command: str, argv: list[str], started: str, ended: str, seconds: float, outcome: str, result=None) -> None:
    work = _work(project_dir)
    if work is None:
        return
    keys = layout.names()["run_log"]
    entry = {
        keys["command"]: command,
        keys["argv"]: argv,
        keys["start"]: started,
        keys["end"]: ended,
        keys["seconds"]: seconds,
        keys["outcome"]: outcome,
        keys["ids"]: result_ids(result),
    }
    if isinstance(result, dict) and isinstance(result.get(keys["stages"]), dict):
        entry[keys["stages"]] = result[keys["stages"]]
    path = work / keys["file"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open(keys["file_mode"]) as f:
        f.write(json.dumps(entry, default=str) + "\n")
    _current.set(None)


def run_log(found: project.Project, now: str | None = None, seconds: float | None = None, stages: dict | None = None) -> list[dict]:
    path = found.work / layout.names()["run_log"]["file"]
    runs_logged = [run for line in path.read_text().splitlines() if line.strip() for run in [_entry(line)] if run] if path.exists() else []
    held = _current.get() or {}
    if held.get("dir") == str(found.dir) and now:
        current = {k: v for k, v in held.items() if k != "dir"}
        keys = layout.names()["run_log"]
        runs_logged.append(
            {
                **current,
                keys["end"]: now,
                keys["seconds"]: seconds or 0.0,
                keys["outcome"]: layout.texts()["run_log"]["running"],
                keys["ids"]: {},
                **({keys["stages"]: stages} if stages else {}),
            }
        )
    return runs_logged


def _entry(line: str) -> dict | None:
    try:
        run = json.loads(line)
    except ValueError:
        return None
    keys = layout.names()["run_log"]
    if not isinstance(run, dict) or not isinstance(run.get(keys["command"]), str) or not isinstance(run.get(keys["outcome"]), str):
        return None
    if not isinstance(run.get(keys["argv"]), list) or not all(isinstance(a, str) for a in run[keys["argv"]]):
        return None
    if not (_aware(run.get(keys["start"])) and _aware(run.get(keys["end"])) and _number(run.get(keys["seconds"]))):
        return None
    stages = run.get(keys["stages"], {})
    if not isinstance(stages, dict) or not all(_number(v) for v in stages.values()):
        return None
    return run


def _aware(text) -> bool:
    try:
        return isinstance(text, str) and config.parse(text).tzinfo is not None
    except ValueError:
        return False


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def current_start() -> str | None:
    return (_current.get() or {}).get(layout.names()["run_log"]["start"])
