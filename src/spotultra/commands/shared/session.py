import dataclasses
import json
import math
import sys
from contextvars import ContextVar
from pathlib import Path

import yaml

from ... import config, datafiles
from ...core import library, project, requirement
from ...core.catalog import layout as catalog_layout
from ...core.catalog import roots as catalog_roots
from ...core.project import PROJECT_FILE, REPORT_FILE, is_guid
from ...core.storage import atomic_json
from ...errors import ProjectError
from ...exchange import instructions, layout, runs
from . import state


def _record_keys() -> dict:
    return layout.names()["project_record"]


def exchange_texts() -> dict:
    return layout.texts()


def exchange_names() -> dict:
    return layout.names()


def option(role: str) -> str:
    return instructions.option(role)


def dest(role: str) -> str:
    return instructions.dest(role)


def project_home(root: Path, kind: str, guid: str) -> Path:
    return root / catalog_layout.PROJECTS_DIR / kind / guid


def project_record(home: Path) -> dict | None:
    try:
        data = json.loads((home / layout.project_file()).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_project_record(home: Path, guid: str, kind: str, directory: Path, held: dict | None = None) -> Path:
    keys = _record_keys()
    home.mkdir(parents=True, exist_ok=True)
    path = home / layout.project_file()
    atomic_json(path, {**(held or {}), keys["project"]: guid, keys["kind"]: kind, keys["directory"]: str(Path(directory).resolve())})
    return path


def recorded_directory(home: Path) -> Path | None:
    found = (project_record(home) or {}).get(_record_keys()["directory"])
    return Path(found) if isinstance(found, str) and found else None


def params(items) -> dict[str, str]:
    values = {}
    for item in items or []:
        key, sep, value = item.partition(layout.names()["param_separator"])
        if not sep or not key.strip():
            raise ProjectError(config.data(*datafiles.MESSAGES_COMMON)["options"]["param_form"].format(item=item))
        values[key.strip()] = value
    return values


def source_file(path: str, values: dict) -> tuple[Path, dict]:
    file = Path(path).expanduser().resolve()
    try:
        text = file.read_text()
        given, held = yaml.safe_load(text), yaml.load(text, Loader=yaml.BaseLoader)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ProjectError(instructions.text("source_file_unreadable", path=file, error=error)) from None
    key = library.spec_keys()[PROJECT_FILE]["params"]
    if not isinstance(given, dict) or not isinstance(given.get(key) or {}, dict):
        raise ProjectError(instructions.text("source_file_not_mapping", path=file))
    params = held[key] if isinstance(given.get(key), dict) else {}
    return file, {**given, key: {**params, **values}}


def _guid(value, where: Path, key: str, what: str) -> None:
    if value is not None and not is_guid(str(value)):
        raise ProjectError(instructions.text("not_guid", where=where, key=key, value=value, what=what))


def _entries(found, where: Path, what: str) -> None:
    keys = library.spec_keys()[PROJECT_FILE]
    kind, path, guid = keys["connection_type"], keys["connection_path"], keys["connection_guid"]
    if not isinstance(found, list) or not all(isinstance(e, dict) and all(e.get(k) for k in (kind, path, guid)) for e in found):
        raise ProjectError(instructions.text("connections_invalid", where=where, key=keys["connections"], type=kind, path=path, connection=guid))
    for entry in found:
        _guid(entry[keys["connection_guid"]], where, keys["connections"], what)


def open_project(path: str | Path) -> project.Project:
    loaded = project.load(path)
    config_file = loaded.dir / PROJECT_FILE
    if not loaded.guid:
        raise ProjectError(instructions.text("no_project_key", path=config_file))
    words = layout.texts()["guid_things"]
    if not loaded.workspace:
        raise ProjectError(instructions.text("workspace_missing", path=config_file))
    keys = library.spec_keys()[PROJECT_FILE]
    _guid(loaded.guid, config_file, keys["project"], words["project"])
    _guid(loaded.workspace, config_file, keys["workspace"], words["workspace"])
    _guid(loaded.model_workspace, config_file, keys["model_workspace"], words["workspace"])
    _guid(loaded.model, config_file, keys["model"], words["model"])
    _guid(loaded.connection, config_file, keys["connection"], words["connection"])
    _entries(loaded.connections, config_file, words["connection"])
    if not loaded.report_only and loaded.path(REPORT_FILE).exists():
        raise ProjectError(
            instructions.text(
                "report_in_model",
                path=loaded.path(REPORT_FILE),
                requirement=loaded.requirement or layout.texts()["placeholders"]["requirement"],
                workspace=loaded.workspace,
            )
        )
    kind = catalog_layout.INTERACTIVE_REPORTS_DIR if loaded.report_only else catalog_layout.SEMANTIC_MODELS_DIR
    home = project_home(catalog_roots.catalog_root(), kind, loaded.guid)
    recorded = recorded_directory(home)
    if recorded is None:
        raise ProjectError(instructions.text("no_project_folder", path=config_file, project=loaded.guid, folder=home))
    if recorded.resolve() != loaded.dir:
        raise ProjectError(instructions.text("wrong_directory", path=config_file, found=loaded.dir, project=loaded.guid, recorded=recorded))
    return dataclasses.replace(loaded, kind=kind, home=home)


class Authorized:
    def __init__(self, read, write):
        self._read, self._write = read, write

    def held(self, workspace: str) -> bool:
        return (self._read() or {}).get(_record_keys()["authorized_workspace"]) == workspace

    def record(self, workspace: str) -> None:
        keys = _record_keys()
        self._write({keys["authorized_utc"]: config.now(), keys["authorized_workspace"]: workspace})


class RequirementAuthorized:
    def __init__(self, home: Path):
        self.home = home

    def held(self, workspace: str) -> bool:
        return requirement.authorized(self.home, workspace)

    def record(self, workspace: str) -> None:
        requirement.authorize(self.home, workspace)


def _requirement_home(found: project.Project) -> Path | None:
    if not found.requirement:
        return None
    try:
        return requirement.locate(catalog_roots.catalog_root(), found.requirement)
    except ProjectError:
        return None


def project_authorization(found: project.Project) -> Authorized | RequirementAuthorized:
    home = _requirement_home(found)
    if home is not None:
        return RequirementAuthorized(home)

    def write(values: dict) -> None:
        write_project_record(found.home, found.guid, found.kind, found.dir, {**(project_record(found.home) or {}), **values})

    return Authorized(lambda: project_record(found.home), write)


def arguments(args) -> dict:
    left_out = {instructions.dest(role) for role in ("authorized", "approved")}
    return {k: v for k, v in vars(args).items() if not callable(v) and k not in left_out and k not in (instructions.ARGV, instructions.JSON)}


def project_run(found: project.Project, args) -> runs.Run:
    subject = layout.project_subject(found.kind, found.guid, found.work)
    given = {**arguments(args), instructions.dest("project"): str(found.dir)}
    return runs.Run(subject, args.command, given, runs.options(args, found.dir), project_authorization(found), lambda kind: state.forget_kind(found, kind))


def finish_runs() -> None:
    runs.finish()


def progress(line: str) -> None:
    print(line, file=sys.stderr)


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
        keys["ids"]: _ids(result),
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


def _ids(result, prefix: str = "", depth: int = 0) -> dict:
    names = layout.names()
    keys = names["run_log"]
    found = {}
    if isinstance(result, dict) and depth < names["limits"]["run_log_id_depth"]:
        for k, v in result.items():
            if isinstance(v, str) and (k == names["result"]["id"] or k.endswith(keys["id_suffix"])):
                found[keys["id_path"].format(prefix=prefix, key=k)] = v
            elif isinstance(v, dict):
                found.update(_ids(v, keys["id_prefix"].format(prefix=prefix, key=k), depth + 1))
    return found


def current_start() -> str | None:
    return (_current.get() or {}).get(layout.names()["run_log"]["start"])
