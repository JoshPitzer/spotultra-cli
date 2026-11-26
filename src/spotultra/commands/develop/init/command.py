import uuid
from pathlib import Path

import yaml

from .... import config, datafiles
from ....core import datasource, library, naming, requirement, settings
from ....core import project as project_spec
from ....core.catalog import inventory as catalog_inventory
from ....core.catalog import layout as catalog_layout
from ....core.catalog import records as catalog_records
from ....core.catalog import roots as catalog_roots
from ....core.catalog import templates as catalog_templates
from ....core.project import MODEL_FILE, PROJECT_FILE, WORKFLOWS, is_guid
from ....errors import ProjectError
from ....exchange import instructions, layout
from ...shared import workspaces
from ...shared.session import authorization, inputs, opening, project_records
from . import sources as init_sources


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["init"]


def run(
    directory: str | None,
    in_catalog: bool,
    template: str | None,
    params: list[str],
    workspace: str | None,
    connection: str | None = None,
    name: str | None = None,
    force: bool = False,
    model: str | None = None,
    model_workspace: str | None = None,
    workflow: str = WORKFLOWS[0],
    requirement_ref: str | None = None,
    report_template: str | None = None,
    source_file: str | None = None,
    authorized: bool = False,
) -> str:
    workspace = _workspace(workspace, requirement_ref)
    template, source_file = _listed(template), _listed(source_file)
    _check_options(template, source_file, model, directory, in_catalog, workspace, model_workspace, connection, bool(requirement_ref))
    kind = catalog_layout.INTERACTIVE_REPORTS_DIR if model else catalog_layout.SEMANTIC_MODELS_DIR
    root_catalog = catalog_roots.catalog_root()
    link = _link(requirement_ref, kind, root_catalog) if requirement_ref else None
    name = name or (link["name"] if link else None)
    if link and not name:
        raise ProjectError(_texts()["no_project_name"].format(requirement=link["requirement"]))
    directory, in_catalog = _place(link, directory, in_catalog, kind, name)
    if bool(directory) == bool(in_catalog):
        raise ProjectError(instructions.text("where_to_develop"))
    guid = _kept(directory, kind, force, root_catalog) or str(uuid.uuid4())
    home = project_records.project_home(root_catalog, kind, guid)
    directory = str(home) if in_catalog else directory
    chosen = _chosen_template(report_template)
    if model:
        text = _init_report(directory, workspace, name, force, model, model_workspace, link, chosen, guid, home, kind)
        _authorize(authorized, Path(directory), workspace)
        return text
    root, path, config_data = _project_values(params, source_file, template, directory, force, link, guid, name, workspace, connection, chosen, workflow)
    return _write_project(root, path, config_data, home, guid, kind, link, authorized, workspace)


def _workspace(given: str | None, requirement_ref: str | None) -> str:
    keys = layout.names()["requirement_record"]
    held = requirement.workspace(requirement.find(catalog_roots.catalog_root(), requirement_ref)) if requirement_ref else {}
    if given is None or workspaces.same_name(held.get(keys["workspace_name"]), given):
        given = held.get(keys["workspace_id"])
    if not given and requirement_ref:
        raise ProjectError(_texts()["no_workspace"].format(requirement=requirement_ref, option=instructions.option("workspace")))
    if not given:
        raise ProjectError(instructions.text("guid_missing", what=layout.texts()["guid_things"]["workspace"], option=instructions.option("workspace")))
    return str(given)


def _check_options(template, source_file, model, directory, in_catalog, workspace, model_workspace, connection, linked) -> None:
    if (model and (template or source_file)) or not (model or template or source_file or linked):
        raise ProjectError(instructions.text("init_kind"))
    if directory and in_catalog:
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


def _listed(value) -> list[str]:
    return [value] if isinstance(value, str) else list(value or [])


def _project_values(params, source_file, template, directory, force, link, guid, name, workspace, connection, chosen, workflow) -> tuple[Path, Path, dict]:
    root = Path(directory).resolve()
    path = root / PROJECT_FILE
    if path.exists() and not force:
        raise ProjectError(_texts()["exists"].format(path=path))
    if link and not link["data_sources"]:
        raise ProjectError(_texts()["no_data_source"].format(requirement=link["requirement"]))
    sources, connections, several = _sources(template, source_file, params, link)
    keys = spec = config.data(*datafiles.PROJECT_SPEC_KEYS)[PROJECT_FILE]
    config_data = {
        keys["project"]: guid,
        keys["name"]: name or root.name,
        keys["workspace"]: workspace,
        **({keys["sources"]: sources} if several else {keys["source"]: next(iter(sources.values()))}),
    }
    if link:
        config_data[spec["requirement"]] = link["requirement"]
        config_data[spec["data_sources"]] = link["data_sources"]
    if several and connections:
        config_data[spec["connections"]] = connections
    if connection:
        config_data[keys["connection"]] = connection
    if chosen:
        config_data[spec["report_template"]] = chosen
    if workflow != WORKFLOWS[0]:
        config_data[spec["workflow"]] = workflow
    return root, path, config_data


def _sources(template: list[str], source_file: list[str], params: list[str], link: dict | None) -> tuple[dict, list[dict], bool]:
    chosen, values = init_sources.given(template, source_file, params)
    if not link:
        init_sources.checked(chosen, values, None)
        return {k: _explicit(v, values.get(k) or {}) for k, v in chosen.items()}, [], any(k is not None for k in chosen)
    root = link["root"]
    named = init_sources.names(root, link["data_sources"])
    init_sources.checked(chosen, values, list(named))
    first = next(iter(named))
    if None in chosen and first in chosen:
        raise ProjectError(_texts()["source_twice"].format(name=first))
    if None in chosen:
        chosen[first] = chosen.pop(None)
    if None in values:
        values[first] = {**values.pop(None), **values.get(first, {})}
    sources, connections = {}, []
    for name, data_source in named.items():
        if name in chosen:
            sources[name], reached = _explicit(chosen[name], values.get(name) or {}), init_sources.reaching(root, data_source)
        else:
            found, reached = init_sources.derived(root, name, data_source)
            sources[name] = _over(found, values.get(name) or {})
        held = init_sources.entry(root, reached) if reached else None
        if held:
            connections.append(held)
    return sources, connections, len(named) > 1


def _explicit(given: tuple[str, str], values: dict) -> dict:
    kind, value = given
    return _templated(value, values) if kind == "template" else _given(value, values)


def _over(source: dict, values: dict) -> dict:
    keys = config.data(*datafiles.PROJECT_SPEC_KEYS)[PROJECT_FILE]
    merged = {**source, keys["params"]: {**(source.get(keys["params"]) or {}), **values}}
    if merged.get(keys["template"]) in library.sources():
        return _templated(merged[keys["template"]], merged[keys["params"]])
    project_spec.resolve(merged)
    return merged


def _write_project(root, path, config_data, home, guid, kind, link, authorized, workspace) -> str:
    root.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(config_data, sort_keys=False, width=layout.names()["output"]["yaml_width"], allow_unicode=True))
    project_records.write_project_record(home, guid, kind, root, project_records.project_record(home))
    loaded = project_spec.load(root)
    table_m = project_spec.resolve_sources(loaded)
    named = config.data(*datafiles.PROJECT_SPEC_KEYS)["source"]["table_m"]
    told = layout.texts()["init"]
    lines = [told["wrote"].format(path=path), _registered(link, guid), told["table_m"].format(table_m=next(iter(table_m.values()))[named].strip())]
    if loaded.sources:
        first = next(iter(loaded.sources))
        lines.append(_texts()["sources_written"].format(names=config.listed(loaded.sources), first=first))
    lines.append(_texts()["workflow"].format(workflow=loaded.workflow))
    lines.append(_next(told, link, root / MODEL_FILE))
    _authorize(authorized, root, workspace)
    return "\n".join(line for line in lines if line) + "\n"


def _place(link: dict | None, directory: str | None, in_catalog: bool, kind: str, name: str | None) -> tuple[str | None, bool]:
    if link is None:
        return directory, in_catalog
    if directory or in_catalog:
        requirement.set_place(link["home"], in_catalog, str(Path(directory).resolve()) if directory else None)
    recorded = requirement.place(link["home"])
    if recorded is None:
        return None, False
    if recorded[0]:
        return None, True
    return str(Path(str(recorded[1])) / kind / str(name).replace("/", "-")), False


def _authorize(authorized: bool, folder: Path, workspace: str) -> None:
    if authorized:
        authorization.project_authorization(opening.open_project(folder)).record(workspace)


def _next(told: dict, link: dict | None, model: Path) -> str:
    if link:
        return told["next_requirement"]
    if model.exists():
        return told["next_model"].format(path=model)
    return told["next"].format(model=MODEL_FILE)


def _templated(template: str, values: dict) -> dict:
    templates = library.sources()
    if template not in templates:
        raise ProjectError(instructions.text("unknown_template", template=template, available=config.listed(templates)))
    source_keys = config.data(*datafiles.PROJECT_SPEC_KEYS)["source"]
    declared = templates[template].get(source_keys["parameters"]) or {}
    unknown = sorted(set(values) - set(declared))
    if unknown:
        listed = config.listed(declared) or instructions.text("no_parameters")
        raise ProjectError(instructions.text("template_unknown_params", template=template, unknown=config.listed(unknown), declared=listed))
    missing = [k for k, v in declared.items() if k not in values and not (isinstance(v, dict) and source_keys["parameter_default"] in v)]
    if missing:
        about = config.listed(instructions.text("template_param_about", name=k, about=(declared[k] or {}).get("about", "")) for k in missing)
        raise ProjectError(instructions.text("template_missing_params", template=template, about=about))
    keys = config.data(*datafiles.PROJECT_SPEC_KEYS)[PROJECT_FILE]
    return {keys["template"]: template, keys["params"]: values}


def _given(path: str, values: dict) -> dict:
    file, given = inputs.source_file(path, values)
    source = project_spec.given_source(given)
    project_spec.resolve_source(project_spec.Project(file.parent, file.stem, "", source))
    return source


def _kept(directory: str | None, kind: str, force: bool, root: Path) -> str | None:
    if not directory or not force:
        return None
    folder = Path(directory).expanduser().resolve()
    try:
        held = (yaml.safe_load((folder / PROJECT_FILE).read_text()) or {}).get(config.data(*datafiles.PROJECT_SPEC_KEYS)[PROJECT_FILE]["project"])
    except (OSError, yaml.YAMLError, AttributeError):
        return None
    if not held or not is_guid(str(held)):
        return None
    recorded = project_records.recorded_directory(project_records.project_home(root, kind, str(held)))
    return str(held) if recorded is not None and recorded.resolve() == folder else None


def _link(reference: str, kind: str, root: Path) -> dict:
    home = requirement.find(root, reference)
    listing = layout.names()["requirement_listing"]
    listed = {r[listing["requirement"]]: r for r in requirement.listing(root)}
    sources = [datasource.locate(root, ds).name for ds in requirement.named_sources(home)]
    return {
        "root": root,
        "home": home,
        "requirement": home.name,
        "name": (listed.get(home.name) or {}).get(listing["name"]),
        "data_sources": sources,
        "kind": kind,
    }


def _registered(link: dict | None, guid: str) -> str:
    if not link:
        return ""
    requirement.register_project(link["home"], link["kind"], guid)
    named = layout.names()["data_source_record"]["name"]
    names = (
        config.listed(datasource.record(link["root"] / catalog_layout.DATA_SOURCES_DIR / ds).get(named) or ds for ds in link["data_sources"])
        if link["data_sources"]
        else _texts()["no_data_sources"]
    )
    return _texts()["registered"].format(requirement=link["requirement"], name=link["name"], names=names, path=link["home"] / requirement.PROJECTS_FILE)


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
    texts = _texts()
    if path.exists() and not force:
        raise ProjectError(texts["exists"].format(path=path))
    keys = spec = config.data(*datafiles.PROJECT_SPEC_KEYS)[PROJECT_FILE]
    config_data = {keys["project"]: guid, keys["name"]: name or root.name, keys["workspace"]: workspace, keys["model"]: model}
    if chosen:
        config_data[spec["report_template"]] = chosen
    if link:
        config_data[spec["requirement"]] = link["requirement"]
        model_project = _model_project(link, model)
        if model_project:
            config_data[spec["model_project"]] = model_project
    if model_workspace and model_workspace != workspace:
        config_data[keys["model_workspace"]] = model_workspace
    root.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(config_data, sort_keys=False, width=layout.names()["output"]["yaml_width"], allow_unicode=True))
    project_records.write_project_record(home, guid, kind, root, project_records.project_record(home))
    loaded = project_spec.load(root)
    lines = [
        layout.texts()["init"]["wrote"].format(path=path),
        _registered(link, guid),
        texts["report_project"].format(
            report=naming.item("report", loaded.dir, loaded.name, loaded.requirement), model=model, workspace=model_workspace or workspace
        ),
        texts["report_template"].format(
            name=catalog_records.template_record(settings.template_dir(loaded.dir, loaded.requirement, loaded.report_template))[
                layout.names()["template_record"]["name"]
            ]
        ),
        texts["next_report"],
    ]
    return "\n".join(line for line in lines if line) + "\n"


def register(command) -> None:
    c = command("init", project=False)
    metavars, own = layout.texts()["metavars"], config.data(*datafiles.HELP_COMMANDS_INIT)["metavars"]
    c.arg(instructions.option("in_catalog"), action="store_true")
    c.arg(instructions.option("directory"), metavar=metavars["directory"])
    c.arg(instructions.option("requirement"), metavar=own["requirement"])
    c.arg(instructions.option("template"), action="append", default=[], metavar=own["template"])
    c.arg(instructions.option("source_file"), action="append", default=[], metavar=own["source_file"])
    c.arg(instructions.option("model"))
    c.arg(instructions.option("model_workspace"))
    c.arg(instructions.option("param"), action="append", default=[], metavar=own["param"])
    c.arg(instructions.option("workspace"), metavar=metavars["guid"])
    c.arg(instructions.option("connection"))
    c.arg(instructions.option("name"))
    c.arg(instructions.option("force"), action="store_true")
    c.arg(instructions.option("workflow"), choices=list(WORKFLOWS), default=WORKFLOWS[0])
    c.arg(instructions.option("report_template"), metavar=own["report_template"])
    c.arg(instructions.option("authorized"), action="store_true")


def invoke(args):
    return run(
        getattr(args, instructions.dest("directory")),
        getattr(args, instructions.dest("in_catalog")),
        getattr(args, instructions.dest("template")),
        getattr(args, instructions.dest("param")),
        args.workspace,
        args.connection,
        getattr(args, instructions.dest("name")),
        getattr(args, instructions.dest("force")),
        args.model,
        args.model_workspace,
        getattr(args, instructions.dest("workflow")),
        getattr(args, instructions.dest("requirement")),
        getattr(args, instructions.dest("report_template")),
        getattr(args, instructions.dest("source_file")),
        getattr(args, instructions.dest("authorized")),
    )
