import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..errors import ProjectError
from . import library, mcode

PROJECT_FILE = "spotultra.yaml"
MODEL_FILE = "model.yaml"
REPORT_FILE = "report.yaml"
CHECKS_FILE = "checks.yaml"
PROFILE_FILE = "profile.md"
BUILD_DIR = "build"
WORK_DIR = ".spotultra"
DISCOVERY_DIR = f"{WORK_DIR}/discovery"
PROBE_DIR = f"{WORK_DIR}/probe"
WORKFLOWS = ("prototype", "production")
RESERVED = {"Source", "SourceTables", "SourceTable", "SampledTable", "ValueKind", "IsDateTime", "ToDateTime"}
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?|[+-]?0[xX][0-9A-Fa-f]+")


@dataclass
class Project:
    dir: Path
    name: str
    workspace: str
    source: dict = field(default_factory=dict)
    connection: str | None = None
    model: str | None = None
    model_workspace: str | None = None
    theme: dict = field(default_factory=dict)
    workflow: str = WORKFLOWS[0]
    requirement: str | None = None
    data_sources: list[str] = field(default_factory=list)
    report_template: str | None = None

    def path(self, name: str) -> Path:
        return self.dir / name

    @property
    def report_only(self) -> bool:
        return bool(self.model)


def load(project_dir: str | Path) -> Project:
    root = Path(project_dir).resolve()
    config_file = root / PROJECT_FILE
    if not config_file.exists():
        raise ProjectError(f"{config_file} not found; see `spotultra guide`")
    try:
        config = yaml.safe_load(config_file.read_text()) or {}
    except yaml.MarkedYAMLError as e:
        mark = e.problem_mark or e.context_mark
        where = f"{config_file}:{mark.line + 1}:{mark.column + 1}" if mark else str(config_file)
        raise ProjectError(f"{where}: invalid YAML: {e.problem or e.context}") from None
    if not isinstance(config, dict):
        raise ProjectError(f"{config_file}: expected keys name, workspace, source, connection")
    workspace = os.environ.get("SPOTULTRA_WORKSPACE") or config.get("workspace")
    if not workspace:
        raise ProjectError(f"{config_file}: set `workspace` (name or id)")
    source = config.get("source") or {}
    if isinstance(source, dict) and isinstance(source.get("params"), dict):
        source = {**source, "params": _raw_params(config_file)}
    model = config.get("model")
    if model is not None and (not isinstance(model, str) or not model.strip()):
        raise ProjectError(f"{config_file}: `model` is the deployed semantic model's name")
    if model and (root / MODEL_FILE).exists():
        raise ProjectError(f"{config_file}: `model: {model}` references a deployed model, but {MODEL_FILE} is also present; a project holds one or the other")
    if model and (root / CHECKS_FILE).exists():
        raise ProjectError(f"{config_file}: a report project does not run {CHECKS_FILE}; checks belong to the model's own project")
    if not model and (root / REPORT_FILE).exists():
        raise ProjectError(
            f"{root / REPORT_FILE} does not belong in a semantic model project: an interactive report is a project of its own under "
            f"projects/interactive-reports, bound to the deployed model. "
            f'Run `spotultra init --requirement {config.get("requirement") or "<id>"} --model "<deployed model name>" '
            f"--workspace {workspace}`, move {REPORT_FILE} into the folder it prints, and ship from there (`spotultra guide report-project`)"
        )
    workspace_of_model = config.get("model_workspace")
    if workspace_of_model is not None and not model:
        raise ProjectError(f"{config_file}: `model_workspace` needs `model`")
    workflow = config.get("workflow", WORKFLOWS[0])
    if workflow not in WORKFLOWS:
        raise ProjectError(f"{config_file}: `workflow` is one of {', '.join(WORKFLOWS)} (default {WORKFLOWS[0]})")
    chosen = config.get("report_template")
    if chosen is not None and (not isinstance(chosen, str) or not chosen.strip()):
        raise ProjectError(
            f"{config_file}: `report_template` is the id or name of a template in the catalog's _settings/report-templates; omit it for the default"
        )
    return Project(
        root,
        config.get("name") or root.name,
        workspace,
        source,
        config.get("connection"),
        model,
        str(workspace_of_model) if workspace_of_model else None,
        _theme(config.get("theme"), root, config_file),
        workflow,
        str(config["requirement"]) if config.get("requirement") else None,
        [str(ds) for ds in config.get("data_sources") or []],
        chosen.strip() if chosen else None,
    )


def set_workflow(project_dir: str | Path, workflow: str) -> Path:
    if workflow not in WORKFLOWS:
        raise ProjectError(f"workflow is one of {', '.join(WORKFLOWS)}")
    config_file = Path(project_dir).resolve() / PROJECT_FILE
    load(project_dir)
    lines = config_file.read_text().splitlines()
    kept = [line for line in lines if not re.match(r"workflow\s*:", line)]
    config_file.write_text("\n".join([*kept, f"workflow: {workflow}"]) + "\n")
    return config_file


def _theme(value, root: Path, config_file: Path) -> dict:
    if value is None:
        return {}
    if isinstance(value, str):
        path = (root / value).resolve()
        if not path.exists():
            raise ProjectError(f"{config_file}: theme file {path} not found")
        value = yaml.safe_load(path.read_text()) or {}
    allowed = {"name", "data_colors", "colors", "fonts", "layout"}
    if not isinstance(value, dict) or set(value) - allowed:
        raise ProjectError(f"{config_file}: `theme` is a file or mapping with any of {sorted(allowed)}, as in the library theme")
    return value


def _raw_params(config_file: Path) -> dict:
    raw = yaml.load(config_file.read_text(), Loader=yaml.BaseLoader) or {}
    params = (raw.get("source") or {}).get("params") or {}
    for key, value in params.items():
        if not isinstance(value, str):
            raise ProjectError(f"{config_file}: source param {key} must be a single value")
    return params


def resolve_source(project: Project) -> dict:
    source = dict(project.source)
    if "template" in source:
        templates = library.sources()
        template = templates.get(source["template"])
        if template is None:
            raise ProjectError(f"unknown source template '{source['template']}'; available: {', '.join(templates)}")
        source = {**{k: template[k] for k in ("parameters", "source_m", "list_m", "table_m", "freshness_m", "list_columns") if k in template}, **source}
    missing = [k for k in ("source_m", "list_m", "table_m") if k not in source]
    if missing:
        raise ProjectError(f"source needs `template` + `params`, or {', '.join(missing)}")
    values = source.get("params") or {}
    declared = source.get("parameters") or {}
    reserved = sorted((set(declared) | set(values)) & RESERVED)
    if reserved:
        raise ProjectError(f"source param names {reserved} are reserved; rename them")
    absent = [k for k, v in declared.items() if k not in values and not (isinstance(v, dict) and "default" in v)]
    if absent:
        raise ProjectError(f"source needs params: {', '.join(absent)}")
    empty = [k for k in declared if k in values and not str(values[k]).strip()]
    if empty:
        raise ProjectError(f"source params {empty} are empty; give each a value")
    for key in ("table_m", "freshness_m"):
        for name, line, column, where in mcode.misplaced_placeholders(str(source.get(key) or "")):
            raise ProjectError(
                f"source {key} line {line}:{column}: placeholder {{{{{name}}}}} is {where}; put it inside an M text literal, "
                f'e.g. Source{{[Name = "{{{{{name}}}}}"]}}'
            )
    expressions = {k: parameter(values.get(k, (v or {}).get("default")), (v or {}).get("type", "Text"), k) for k, v in declared.items()}
    expressions["Source"] = source["source_m"].strip()
    return {**source, "expressions": expressions}


def parameter(value, m_type: str = "Text", name: str = "") -> str:
    if m_type == "Number":
        if not _NUMBER.fullmatch(str(value).strip()):
            raise ProjectError(f"source param {name or value}: '{value}' is not an M number (decimal, or 0x hex)")
        literal = str(value).strip()
    else:
        literal = mcode.text(value)
    return f'{literal} meta [IsParameterQuery = true, Type = "{m_type}", IsParameterQueryRequired = true]'


def fill(text: str, values: dict) -> str:
    def replace(match: re.Match) -> str:
        key = match.group(1)
        if key not in values:
            raise ProjectError(f"missing template value: {key}")
        return mcode.escape(values[key])

    return mcode.PLACEHOLDER.sub(replace, text)
