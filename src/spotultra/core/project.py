import datetime
import os
import re
import uuid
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
DISCOVERY_DIR = library.exchange_names()["work_files"]["discovery"]
PROBE_DIR = library.exchange_names()["work_files"]["probe"]
WORKFLOWS = ("prototype", "production")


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
    guid: str | None = None
    kind: str | None = None
    home: Path | None = None
    connections: list = field(default_factory=list)

    def path(self, name: str) -> Path:
        return self.dir / name

    @property
    def work(self) -> Path:
        return (self.home or self.dir) / WORK_DIR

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
    source = config.get("source") or {}
    if isinstance(source, dict) and isinstance(source.get("params"), dict):
        source = {**source, "params": _raw_params(config_file)}
    model = config.get("model")
    if model and (root / MODEL_FILE).exists():
        raise ProjectError(f"{config_file}: `model: {model}` references a deployed model, but {MODEL_FILE} is also present; a project holds one or the other")
    if model and (root / CHECKS_FILE).exists():
        raise ProjectError(f"{config_file}: a report project does not run {CHECKS_FILE}; checks belong to the model's own project")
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
    project_key = library.exchange_names()["project_config"]["project"]
    return Project(
        root,
        config.get("name") or root.name,
        str(workspace) if workspace else "",
        source,
        config.get("connection"),
        str(model) if model else None,
        str(workspace_of_model) if workspace_of_model else None,
        _theme(config.get("theme"), root, config_file),
        workflow,
        str(config["requirement"]) if config.get("requirement") else None,
        [str(ds) for ds in config.get("data_sources") or []],
        chosen.strip() if chosen else None,
        str(config[project_key]) if config.get(project_key) else None,
        connections=config.get(library.spec_keys()[PROJECT_FILE]["connections"]) or [],
    )


def is_guid(text: str) -> bool:
    try:
        return str(uuid.UUID(str(text))) == str(text).strip().lower()
    except ValueError:
        return False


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
    keys = _spec()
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
    declared = source.get(keys["parameters"]) or {}
    held = {name.casefold() for name in keys["reserved"]}
    reserved = sorted(name for name in set(declared) | set(values) if name.casefold() in held)
    if reserved:
        raise ProjectError(library.refusal("source_params_reserved", reserved=reserved))
    absent = [k for k, v in declared.items() if k not in values and not (isinstance(v, dict) and "default" in v)]
    if absent:
        raise ProjectError(f"source needs params: {', '.join(absent)}")
    empty = [k for k in declared if k in values and not str(values[k]).strip()]
    if empty:
        raise ProjectError(f"source params {empty} are empty; give each a value")
    expressions = {
        k: parameter(values.get(k, (v or {}).get(keys["parameter_default"])), (v or {}).get(keys["parameter_type"], keys["default_type"]), k)
        for k, v in declared.items()
    }
    expressions[keys["expression"]] = source["source_m"].strip()
    return {**source, "expressions": expressions}


def given_source(source: dict) -> dict:
    names, parameters = library.exchange_names(), _spec()["parameters"]
    return {**source, parameters: source.get(parameters) or {}, names["project_config"]["template"]: names["profile_source"]["laid_over"]}


def parameter(value, m_type: str, name: str) -> str:
    keys = _spec()
    if m_type not in keys["types"]:
        listed = library.exchange_texts()["joins"]["list"].join(keys["types"])
        raise ProjectError(library.refusal("source_param_type_unknown", name=name, type=m_type, types=listed))
    found = literal(value, m_type)
    if found is None:
        raise ProjectError(library.refusal("source_param_invalid", name=name, value=value, type=m_type, form=keys["types"][m_type]["form"]))
    return keys["parameter"].format(literal=found, type=m_type)


def literal(value, m_type: str) -> str | None:
    kind = _spec()["types"][m_type]
    given = str(value).strip()
    if "kinds" in kind:
        return next((found for each in kind["kinds"] if (found := literal(value, each)) is not None), None)
    if "choices" in kind:
        return kind["choices"].get(given.casefold())
    match = re.fullmatch(kind["pattern"], given) if "pattern" in kind else None
    if "pattern" in kind and match is None:
        return None
    groups = {k: v for k, v in (match.groupdict() if match else {}).items() if v is not None}
    fields = {"value": given, "text": mcode.text(value), **(kind.get("defaults") or {}), **groups}
    if "calendar" in kind:
        try:
            datetime.date(*(int(fields[k]) for k in kind["calendar"]))
        except ValueError:
            return None
    return kind["literal"].format(**fields)


def fill(text: str, values: dict, kinds: dict | None = None) -> str:
    keys = _spec()
    bare = mcode.bare_placeholders(text, keys["syntax"])

    def replace(match: re.Match) -> str:
        key = match.group(1)
        if key not in values:
            raise ProjectError(f"missing template value: {key}")
        if match.start() not in bare:
            return mcode.escape(values[key])
        kind = (kinds or {}).get(key)
        if kind in keys["kind_literals"]:
            return keys["kind_literals"][kind]
        m_type = keys["value_kinds"].get(type(values[key]).__name__, keys["value_kind_default"]) if kind is None else keys["kind_types"].get(kind)
        found = None if m_type is None else literal(values[key], m_type)
        if found is None:
            form = keys["kind_form"] if m_type is None else keys["types"][m_type]["form"]
            raise ProjectError(library.refusal("placeholder_value_invalid", name=key, value=values[key], type=m_type or kind, form=form))
        return found

    return mcode.PLACEHOLDER.sub(replace, text)


def _spec() -> dict:
    return library.spec_keys()["source"]
