import uuid
from pathlib import Path

import yaml

from ...core import datasource, library, naming, requirement, settings
from ...core import project as project_spec
from ...core.catalog import inventory as catalog_inventory
from ...core.catalog import layout as catalog_layout
from ...core.catalog import records as catalog_records
from ...core.catalog import roots as catalog_roots
from ...core.catalog import templates as catalog_templates
from ...core.project import PROJECT_FILE, WORKFLOWS, is_guid
from ...errors import ProjectError
from ...exchange import instructions, layout
from ..shared import session


def run(
    directory: str | None,
    in_catalog: bool,
    template: str | None,
    params: list[str],
    workspace: str,
    connection: str | None = None,
    name: str | None = None,
    force: bool = False,
    model: str | None = None,
    model_workspace: str | None = None,
    workflow: str = WORKFLOWS[0],
    requirement_ref: str | None = None,
    report_template: str | None = None,
    source_file: str | None = None,
) -> str:
    if [bool(template), bool(source_file), bool(model)].count(True) != 1:
        raise ProjectError(instructions.text("init_kind"))
    if bool(directory) == bool(in_catalog):
        raise ProjectError(instructions.text("where_to_develop"))
    things = layout.texts()["guid_things"]
    for option, value, what in (
        (instructions.option("workspace"), workspace, "workspace"),
        (instructions.option("model"), model, "model"),
        (instructions.option("model_workspace"), model_workspace, "workspace"),
        (instructions.option("connection"), connection, "connection"),
    ):
        if value is not None and not is_guid(value):
            raise ProjectError(instructions.text("not_guid", where="init", key=option, value=value, what=things[what]))
    kind = catalog_layout.INTERACTIVE_REPORTS_DIR if model else catalog_layout.SEMANTIC_MODELS_DIR
    root_catalog = catalog_roots.catalog_root()
    guid = _kept(directory, kind, force, root_catalog) or str(uuid.uuid4())
    home = session.project_home(root_catalog, kind, guid)
    link = _link(requirement_ref, kind, root_catalog) if requirement_ref else None
    directory = str(home) if in_catalog else directory
    name = name or (link["name"] if link else None)
    if link and not name:
        raise ProjectError(
            f"requirement {link['requirement']} has no project name: "
            f"its extracted/{requirement.OVERVIEW_KIND} has no `{requirement.FIELD_KEY}: {requirement.NAME_FIELD}` item. "
            f"Add one (what the deliverable will be called; ask the user when the material does not say) to "
            f"{link['home'] / requirement.EXTRACTED_DIR / requirement.OVERVIEW_KIND / f'{requirement.OVERVIEW_KIND}.yaml'}, "
            f"run `spotultra requirement check {link['requirement']}`, then init again"
        )
    chosen = _chosen_template(report_template)
    if model:
        return _init_report(directory, workspace, name, force, model, model_workspace, link, chosen, guid, home, kind)
    values = {}
    for item in params or []:
        key, sep, value = item.partition("=")
        if not sep or not key.strip():
            raise ProjectError(f"--param {item}: use NAME=VALUE")
        values[key.strip()] = value
    source = _given(source_file, values) if source_file else _templated(template, values)
    root = Path(directory).resolve()
    path = root / PROJECT_FILE
    if path.exists() and not force:
        raise ProjectError(f"{path} already exists; pass --force to overwrite it")
    if link and not link["data_sources"]:
        raise ProjectError(
            f"requirement {link['requirement']} names no data source: add `data_source: <id>` to its extracted/sources items "
            f"and run `spotultra requirement check {link['requirement']}`; `spotultra data-source` lists the ids"
        )
    keys = layout.names()["project_config"]
    config_data = {
        keys["project"]: guid,
        keys["name"]: name or root.name,
        keys["workspace"]: workspace,
        keys["source"]: source,
    }
    if link:
        config_data["requirement"] = link["requirement"]
        config_data["data_sources"] = link["data_sources"]
    if connection:
        config_data["connection"] = connection
    if chosen:
        config_data["report_template"] = chosen
    if workflow != WORKFLOWS[0]:
        config_data["workflow"] = workflow
    root.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(config_data, sort_keys=False, width=200, allow_unicode=True))
    session.write_project_record(home, guid, kind, root, session.project_record(home))
    loaded = project_spec.load(root)
    table_m = project_spec.resolve_source(loaded)["table_m"].strip()
    told = layout.texts()["init"]
    lines = [told["wrote"].format(path=path), _registered(link, guid), told["table_m"].format(table_m=table_m)]
    lines.append(f"workflow: {loaded.workflow}")
    lines.append("next: `spotultra discover`; it prints the model guide")
    return "\n".join(line for line in lines if line) + "\n"


def _templated(template: str, values: dict) -> dict:
    joins = layout.texts()["joins"]
    templates = library.sources()
    if template not in templates:
        raise ProjectError(instructions.text("unknown_template", template=template, available=joins["list"].join(templates)))
    declared = templates[template].get("parameters") or {}
    unknown = sorted(set(values) - set(declared))
    if unknown:
        listed = joins["list"].join(declared) or instructions.text("no_parameters")
        raise ProjectError(instructions.text("template_unknown_params", template=template, unknown=unknown, declared=listed))
    missing = [k for k, v in declared.items() if k not in values and not (isinstance(v, dict) and "default" in v)]
    if missing:
        about = joins["items"].join(instructions.text("template_param_about", name=k, about=(declared[k] or {}).get("about", "")) for k in missing)
        raise ProjectError(instructions.text("template_missing_params", template=template, missing=joins["list"].join(missing), about=about))
    keys = layout.names()["project_config"]
    return {keys["template"]: template, keys["params"]: values}


def _given(path: str, values: dict) -> dict:
    file, given = session.source_file(path, values)
    source = project_spec.given_source(given)
    project_spec.resolve_source(project_spec.Project(file.parent, file.stem, "", source))
    return source


def _kept(directory: str | None, kind: str, force: bool, root: Path) -> str | None:
    if not directory or not force:
        return None
    folder = Path(directory).expanduser().resolve()
    try:
        held = (yaml.safe_load((folder / PROJECT_FILE).read_text()) or {}).get(layout.names()["project_config"]["project"])
    except (OSError, yaml.YAMLError, AttributeError):
        return None
    if not held or not is_guid(str(held)):
        return None
    recorded = session.recorded_directory(session.project_home(root, kind, str(held)))
    return str(held) if recorded is not None and recorded.resolve() == folder else None


def _link(reference: str, kind: str, root: Path) -> dict:
    home = requirement.find(root, reference)
    listed = {r["requirement"]: r for r in requirement.listing(root)}
    sources = [datasource.locate(root, ds).name for ds in requirement.named_sources(home)]
    return {
        "root": root,
        "home": home,
        "requirement": home.name,
        "name": (listed.get(home.name) or {}).get("name"),
        "data_sources": sources,
        "kind": kind,
    }


def _registered(link: dict | None, guid: str) -> str:
    if not link:
        return ""
    requirement.register_project(link["home"], link["kind"], guid)
    names = (
        ", ".join(datasource.record(link["root"] / catalog_layout.DATA_SOURCES_DIR / ds).get("name") or ds for ds in link["data_sources"])
        if link["data_sources"]
        else "none"
    )
    return f"requirement: {link['requirement']} ({link['name']}); data sources: {names}; registered in {link['home'] / requirement.PROJECTS_FILE}"


def _model_project(link: dict, model: str) -> str | None:
    for pid in requirement.projects_of(link["home"])[catalog_layout.SEMANTIC_MODELS_DIR]:
        if catalog_inventory.deployed_model(link["root"], pid)[0] == model:
            return pid
    return None


def _chosen_template(reference: str | None) -> str | None:
    if not reference:
        return None
    root = catalog_roots.catalog_root()
    return catalog_templates.locate_report_template(root, reference).name


def _init_report(
    directory: str,
    workspace: str,
    name: str | None,
    force: bool,
    model: str,
    model_workspace: str | None,
    link: dict | None,
    chosen: str | None,
    guid: str,
    home: Path,
    kind: str,
) -> str:
    root = Path(directory).resolve()
    path = root / PROJECT_FILE
    if path.exists() and not force:
        raise ProjectError(f"{path} already exists; pass --force to overwrite it")
    keys = layout.names()["project_config"]
    config_data = {keys["project"]: guid, keys["name"]: name or root.name, keys["workspace"]: workspace, keys["model"]: model}
    if chosen:
        config_data["report_template"] = chosen
    if link:
        config_data["requirement"] = link["requirement"]
        model_project = _model_project(link, model)
        if model_project:
            config_data["model_project"] = model_project
    if model_workspace and model_workspace != workspace:
        config_data["model_workspace"] = model_workspace
    root.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(config_data, sort_keys=False, width=200, allow_unicode=True))
    session.write_project_record(home, guid, kind, root, session.project_record(home))
    loaded = project_spec.load(root)
    lines = [
        f"wrote {path}",
        _registered(link, guid),
        f"report project: the report is named '{naming.item('report', loaded.dir, loaded.name, loaded.requirement)}' "
        f"and binds to the deployed semantic model '{model}' in workspace "
        f"'{model_workspace or workspace}'; nothing here builds, deploys or refreshes that model",
        f"report template: {catalog_records.template_record(settings.template_dir(loaded.dir, loaded.requirement, loaded.report_template))['name']}",
        "next: `spotultra dictionary` (reads the deployed model into dictionary.md), write report.yaml, `spotultra check`, `spotultra ship`",
    ]
    return "\n".join(line for line in lines if line) + "\n"


def register(command) -> None:
    c = command("init", project=False)
    metavars = layout.texts()["metavars"]
    c.arg(instructions.option("in_catalog"), action="store_true")
    c.arg(instructions.option("directory"), metavar=metavars["directory"])
    c.arg("--requirement", metavar="ID")
    c.arg("--template")
    c.arg(instructions.option("source_file"), metavar=metavars["source_file"])
    c.arg("--model")
    c.arg("--model-workspace")
    c.arg("--param", action="append", default=[], metavar="NAME=VALUE")
    c.arg(instructions.option("workspace"), required=True, metavar=metavars["guid"])
    c.arg("--connection")
    c.arg("--name")
    c.arg("--force", action="store_true")
    c.arg("--workflow", choices=list(WORKFLOWS), default=WORKFLOWS[0])
    c.arg("--report-template", metavar="ID|NAME")


def invoke(args):
    return run(
        getattr(args, instructions.dest("directory")),
        getattr(args, instructions.dest("in_catalog")),
        args.template,
        args.param,
        args.workspace,
        args.connection,
        args.name,
        args.force,
        args.model,
        args.model_workspace,
        args.workflow,
        args.requirement,
        args.report_template,
        getattr(args, instructions.dest("source_file")),
    )
