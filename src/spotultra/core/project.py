import datetime
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .. import config, datafiles, textfiles, yamltext
from ..errors import ProjectError
from . import library, mcode

PROJECT_FILE = library.exchange_names()["project_paths"]["project"]
MODEL_FILE = library.exchange_names()["project_paths"]["model"]
REPORT_FILE = library.exchange_names()["project_paths"]["report"]
CHECKS_FILE = library.exchange_names()["project_paths"]["checks"]
PROFILE_FILE = library.exchange_names()["project_paths"]["profile"]
BUILD_DIR = library.exchange_names()["project_paths"]["build"]
WORK_DIR = library.exchange_names()["project_paths"]["work"]
EVIDENCE_DIR = library.exchange_names()["evidence"]["folder"]
DISCOVERY_DIR = library.exchange_names()["work_files"]["discovery"]
PROBE_DIR = library.exchange_names()["work_files"]["probe"]
WORKFLOWS = tuple(library.spec_keys()[PROJECT_FILE]["workflows"])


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
    sources: dict = field(default_factory=dict)
    catalog: Path | None = None

    def path(self, name: str) -> Path:
        return self.dir / name

    @property
    def named_sources(self) -> dict:
        return self.sources or {None: self.source}

    @property
    def first_source(self) -> str | None:
        return next(iter(self.sources), None)

    def prefix(self, source: str | None) -> str | None:
        return None if source in (None, self.first_source) else source

    def source_expression(self, source: str | None = None) -> str:
        return mcode.qualified(self.prefix(source), _spec()["expression"])

    @property
    def work(self) -> Path:
        return (self.home or self.dir) / WORK_DIR

    @property
    def evidence(self) -> Path:
        return evidence_folder(self.dir)

    @property
    def report_only(self) -> bool:
        return bool(self.model)


def evidence_folder(files: str | Path) -> Path:
    return Path(files) / EVIDENCE_DIR


def load(project_dir: str | Path, *, workspace_override: str | None = None) -> Project:
    root = Path(project_dir).resolve()
    config_file = root / PROJECT_FILE
    texts, keys = _texts(), _keys()
    if not config_file.exists():
        raise ProjectError(texts["not_found"].format(path=config_file))
    try:
        given = yamltext.read(config_file) or {}
    except yaml.MarkedYAMLError as e:
        mark = e.problem_mark or e.context_mark
        location = config.data(*datafiles.MESSAGES_CORE_CORE)["specyaml"]["location"]
        where = location.format(name=config_file, line=mark.line + 1, column=mark.column + 1) if mark else str(config_file)
        raise ProjectError(config.data(*datafiles.MESSAGES_COMMON)["files"]["invalid_yaml"].format(path=where, error=e.problem or e.context)) from None
    if not isinstance(given, dict):
        raise ProjectError(texts["not_mapping"].format(path=config_file))
    workspace = workspace_override or given.get(keys["workspace"])
    source = given.get(keys["source"]) or {}
    if isinstance(source, dict) and isinstance(source.get(keys["params"]), dict):
        source = {**source, keys["params"]: _raw_params(config_file)}
    sources = _sources(given, config_file)
    if sources and given.get(keys["source"]):
        raise ProjectError(texts["source_and_sources"].format(path=config_file))
    source = sources[next(iter(sources))] if sources else source
    model = given.get(keys["model"])
    check_kind_files(root, model, given.get(keys["requirement"]), workspace)
    workspace_of_model = given.get(keys["model_workspace"])
    if workspace_of_model is not None and not model:
        raise ProjectError(texts["model_workspace"].format(path=config_file))
    workflow = given.get(keys["workflow"], WORKFLOWS[0])
    if workflow not in WORKFLOWS:
        raise ProjectError(texts["workflow"].format(path=config_file, default=WORKFLOWS[0], workflows=config.listed(WORKFLOWS)))
    chosen = given.get(keys["report_template"])
    if chosen is not None and (not isinstance(chosen, str) or not chosen.strip()):
        raise ProjectError(texts["report_template"].format(path=config_file))
    return Project(
        root,
        given.get(keys["name"]) or root.name,
        str(workspace) if workspace else "",
        source,
        given.get(keys["connection"]),
        str(model) if model else None,
        str(workspace_of_model) if workspace_of_model else None,
        _theme(given.get(keys["theme"]), root, config_file),
        workflow,
        str(given[keys["requirement"]]) if given.get(keys["requirement"]) else None,
        [str(ds) for ds in given.get(keys["data_sources"]) or []],
        chosen.strip() if chosen else None,
        str(given[keys["project"]]) if given.get(keys["project"]) else None,
        connections=given.get(keys["connections"]) or [],
        sources=sources,
    )


def check_kind_files(root: Path, model: str | None, requirement: str | None, workspace: str | None) -> None:
    if model and (root / MODEL_FILE).exists():
        raise ProjectError(_texts()["model_and_file"].format(path=root / PROJECT_FILE, model=model, model_file=MODEL_FILE))
    if model and (root / CHECKS_FILE).exists():
        raise ProjectError(_texts()["report_checks"].format(path=root / PROJECT_FILE, checks_file=CHECKS_FILE))
    if not model and (root / REPORT_FILE).exists():
        instructions = config.data(*datafiles.EXCHANGE_INSTRUCTIONS)
        requirement = requirement or instructions["placeholders"]["requirement"]
        workspace = workspace if is_guid(str(workspace)) else instructions["catalog_placeholders"]["workspace"]
        raise ProjectError(_texts()["report_in_model"].format(path=root / REPORT_FILE, requirement=requirement, workspace=workspace))


def _sources(given: dict, config_file: Path) -> dict:
    keys, texts, spec = _keys(), _texts(), _spec()
    found = given.get(keys["sources"])
    if found is None:
        return {}
    if not isinstance(found, dict) or not found or not all(isinstance(v, dict) for v in found.values()):
        raise ProjectError(texts["sources_mapping"].format(path=config_file))
    for name in found:
        if not re.fullmatch(spec["source_name"], str(name)):
            example = mcode.qualified(str(name), spec["expression"])
            raise ProjectError(texts["source_name"].format(path=config_file, name=name, example=example))
    raw = (yaml.load(textfiles.read(config_file), Loader=yaml.BaseLoader) or {}).get(keys["sources"]) or {}
    return {
        str(name): {**entry, keys["params"]: _single(raw.get(str(name), {}).get(keys["params"]) or {}, config_file)}
        if isinstance(entry.get(keys["params"]), dict)
        else entry
        for name, entry in found.items()
    }


def is_guid(text: str) -> bool:
    try:
        return str(uuid.UUID(str(text))) == str(text).strip().lower()
    except ValueError:
        return False


def set_workflow(project: Project, workflow: str) -> Path:
    if workflow not in WORKFLOWS:
        raise ProjectError(_texts()["workflow_set"].format(workflows=config.listed(WORKFLOWS)))
    config_file = project.path(PROJECT_FILE)
    keys = _keys()
    lines = textfiles.read(config_file).splitlines()
    kept = [line for line in lines if not re.match(keys["key_line"].format(key=keys["workflow"]), line)]
    textfiles.write(config_file, "\n".join([*kept, keys["key_value"].format(key=keys["workflow"], value=workflow)]) + "\n")
    return config_file


def _theme(value, root: Path, config_file: Path) -> dict:
    if value is None:
        return {}
    if isinstance(value, str):
        path = (root / value).resolve()
        if not path.exists():
            raise ProjectError(_texts()["theme_missing"].format(path=config_file, theme=path))
        value = yamltext.read(path) or {}
    theme = config.data(*datafiles.REPORT_THEME)
    allowed = {key for key in (*theme["theme_keys"], *theme["override_extra_keys"]) if key != "brand"}
    if not isinstance(value, dict) or set(value) - allowed:
        raise ProjectError(_texts()["theme_keys"].format(path=config_file, keys=config.listed(sorted(allowed))))
    return value


def _raw_params(config_file: Path) -> dict:
    keys = _keys()
    raw = yaml.load(textfiles.read(config_file), Loader=yaml.BaseLoader) or {}
    return _single((raw.get(keys["source"]) or {}).get(keys["params"]) or {}, config_file)


def _single(params: dict, config_file: Path) -> dict:
    for key, value in params.items():
        if not isinstance(value, str):
            raise ProjectError(_texts()["single_value"].format(path=config_file, key=key))
    return params


def resolve_source(project: Project, templates: dict) -> dict:
    return resolve(project.source, templates)


def resolve_sources(project: Project, templates: dict) -> dict[str | None, dict]:
    if not project.sources:
        return {None: resolve(project.source, templates)}
    resolved, owners = {}, {}
    for name, given in project.sources.items():
        try:
            resolved[name] = resolve(given, templates, project.prefix(name))
        except ProjectError as e:
            raise ProjectError(_texts()["in_source"].format(name=name, message=e)) from None
        for expression in resolved[name]["expressions"]:
            if expression in owners:
                raise ProjectError(_texts()["source_names_clash"].format(first=owners[expression], other=name, name=expression))
            owners[expression] = name
    return resolved


def resolve(given: dict, templates: dict, prefix: str | None = None) -> dict:
    keys, named = _spec(), _keys()
    source = dict(given)
    if named["template"] in source:
        template = templates.get(source[named["template"]])
        if template is None:
            raise ProjectError(library.refusal("unknown_template", template=source[named["template"]], available=config.listed(templates)))
        copied = (keys["parameters"], named["source_m"], named["list_m"], keys["table_m"], named["freshness_m"], named["list_columns"])
        if named["source_m"] not in given:
            copied += (named["sample_m"], named["preview_page_m"], named["full_export_bytes"])
        source = {**{k: template[k] for k in copied if k in template}, **source}
    missing = [k for k in (named["source_m"], named["list_m"], keys["table_m"]) if k not in source]
    if missing:
        raise ProjectError(_texts()["source_needs"].format(keys=config.listed(missing)))
    values = source.get(named["params"]) or {}
    declared = source.get(keys["parameters"]) or {}
    held = {name.casefold() for name in keys["reserved"]}
    reserved = sorted(name for name in set(declared) | set(values) if name.casefold() in held)
    if reserved:
        raise ProjectError(library.refusal("source_params_reserved", reserved=config.listed(reserved)))
    absent = [k for k, v in declared.items() if k not in values and not (isinstance(v, dict) and keys["parameter_default"] in v)]
    if absent:
        raise ProjectError(_texts()["params_needed"].format(params=config.listed(absent)))
    empty = [k for k in declared if k in values and not str(values[k]).strip()]
    if empty:
        raise ProjectError(_texts()["params_empty"].format(params=config.listed(empty)))
    expressions = {
        k: parameter(values.get(k, (v or {}).get(keys["parameter_default"])), (v or {}).get(keys["parameter_type"], keys["default_type"]), k)
        for k, v in declared.items()
    }
    expressions[keys["expression"]] = source[named["source_m"]].strip()
    if prefix is None:
        return {**source, "expressions": expressions}
    names = {k: mcode.qualified(prefix, k) for k in expressions}
    m_keys = (named["source_m"], named["list_m"], keys["table_m"], named["freshness_m"])
    moved = {k: mcode.renamed(str(source[k]), names) for k in m_keys if source.get(k)}
    return {**source, **moved, "expressions": {names[k]: mcode.renamed(v, names) for k, v in expressions.items()}}


def given_source(source: dict) -> dict:
    names, parameters = library.exchange_names(), _spec()["parameters"]
    return {**source, parameters: source.get(parameters) or {}, _keys()["template"]: names["profile_source"]["laid_over"]}


def parameter(value, m_type: str, name: str) -> str:
    keys = _spec()
    if m_type not in keys["types"]:
        raise ProjectError(library.refusal("source_param_type_unknown", name=name, type=m_type, types=config.listed(keys["types"])))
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
            raise ProjectError(_texts()["missing_value"].format(key=key))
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


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_CORE)["project"]


def _keys() -> dict:
    return library.spec_keys()[PROJECT_FILE]


def _spec() -> dict:
    return library.spec_keys()["source"]


def settings(folder: Path) -> dict:
    path = folder / PROJECT_FILE
    try:
        data = yamltext.read(path) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}
