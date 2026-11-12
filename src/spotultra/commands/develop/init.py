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
from ...core.project import PROJECT_FILE, WORKFLOWS, Project
from ...errors import ProjectError
from ...service import fabric
from ..shared import state


def run(
    directory: str | None,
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
) -> str:
    if bool(template) == bool(model):
        raise ProjectError("init needs --template <source template> for a model project, or --model <deployed model name> for a report project")
    kind = catalog_layout.INTERACTIVE_REPORTS_DIR if model else catalog_layout.SEMANTIC_MODELS_DIR
    link = _link(requirement_ref, kind) if requirement_ref else None
    directory = directory or (link["folder"] if link else ".")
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
        return _init_report(directory, workspace, name, force, model, model_workspace, link, chosen)
    templates = library.sources()
    if template not in templates:
        raise ProjectError(f"unknown source template '{template}'; available: {', '.join(templates)}")
    declared = templates[template].get("parameters") or {}
    values = {}
    for item in params or []:
        key, sep, value = item.partition("=")
        if not sep or not key.strip():
            raise ProjectError(f"--param {item}: use NAME=VALUE")
        values[key.strip()] = value
    unknown = sorted(set(values) - set(declared))
    if unknown:
        raise ProjectError(f"template {template} has no parameters {unknown}; its parameters: {', '.join(declared) or 'none'}")
    missing = [k for k, v in declared.items() if k not in values and not (isinstance(v, dict) and "default" in v)]
    if missing:
        about = "; ".join(f"{k}: {(declared[k] or {}).get('about', '')}" for k in missing)
        raise ProjectError(f"template {template} needs --param for {', '.join(missing)} ({about})")
    root = Path(directory).resolve()
    path = root / PROJECT_FILE
    if path.exists() and not force:
        raise ProjectError(f"{path} already exists; pass --force to overwrite it")
    if link and not link["data_sources"]:
        raise ProjectError(
            f"requirement {link['requirement']} names no data source: add `data_source: <id>` to its extracted/sources items "
            f"and run `spotultra requirement check {link['requirement']}`; `spotultra data-source` lists the ids"
        )
    config_data = {"name": name or root.name, "workspace": workspace, "source": {"template": template, "params": values}}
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
    loaded = project_spec.load(root)
    table_m = project_spec.resolve_source(loaded)["table_m"].strip()
    lines = [f"wrote {path}", _registered(link, root), f"table_m (what an `m:` table uses to reach a source table):\n{table_m}", _same_named(loaded)]
    lines.append(f"workflow: {loaded.workflow}")
    lines.append("next: `spotultra discover`; it prints the model guide")
    return "\n".join(line for line in lines if line) + "\n"


def _link(reference: str, kind: str) -> dict:
    root = catalog_roots.resolve(None, Path.cwd())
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
        "folder": str(root / catalog_layout.PROJECTS_DIR / kind / str(uuid.uuid4())),
    }


def _registered(link: dict | None, root: Path) -> str:
    if not link:
        return ""
    requirement.register_project(link["home"], link["kind"], root.name)
    names = (
        ", ".join(datasource.record(link["root"] / catalog_layout.DATA_SOURCES_DIR / ds).get("name") or ds for ds in link["data_sources"])
        if link["data_sources"]
        else "none"
    )
    return f"requirement: {link['requirement']} ({link['name']}); data sources: {names}; registered in {link['home'] / requirement.PROJECTS_FILE}"


def _model_project(link: dict, model: str) -> str | None:
    for pid in requirement.projects_of(link["home"])[catalog_layout.SEMANTIC_MODELS_DIR]:
        folder = link["root"] / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR / pid
        if catalog_inventory.deployed_model(folder)[0] == model:
            return pid
    return None


def _chosen_template(reference: str | None) -> str | None:
    if not reference:
        return None
    root = catalog_roots.resolve(None, Path.cwd())
    return catalog_templates.locate_report_template(root, reference).name


def _init_report(
    directory: str, workspace: str, name: str | None, force: bool, model: str, model_workspace: str | None, link: dict | None = None, chosen: str | None = None
) -> str:
    root = Path(directory).resolve()
    path = root / PROJECT_FILE
    if path.exists() and not force:
        raise ProjectError(f"{path} already exists; pass --force to overwrite it")
    config_data = {"name": name or root.name, "workspace": workspace, "model": model}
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
    loaded = project_spec.load(root)
    lines = [
        f"wrote {path}",
        _registered(link, root),
        f"report project: the report is named '{naming.item('report', loaded.dir, loaded.name, loaded.requirement)}' "
        f"and binds to the deployed semantic model '{model}' in workspace "
        f"'{model_workspace or workspace}'; nothing here builds, deploys or refreshes that model",
        f"report template: {catalog_records.template_record(settings.template_dir(loaded.dir, loaded.requirement, loaded.report_template))['name']}",
        _same_named(loaded),
        "next: `spotultra dictionary` (reads the deployed model into dictionary.md), write report.yaml, `spotultra check`, `spotultra ship`",
    ]
    return "\n".join(line for line in lines if line) + "\n"


def _deployable(project: Project) -> list[tuple[str, str]]:
    if project.report_only:
        return [("Report", naming.item("report", project.dir, project.name, project.requirement))]
    names = dict.fromkeys(
        [
            project.name,
            naming.item("semantic_model", project.dir, project.name, project.requirement),
            naming.item("discovery", project.dir, project.name, project.requirement),
        ]
    )
    return [(item_type, name) for name in names for item_type in ("SemanticModel", "Report")]


def _same_named(project: Project) -> str:
    try:
        workspace = fabric.workspace_id(project.workspace)
        found = [
            (item_type, name, item_id)
            for item_type, name in _deployable(project)
            for item_id in [fabric.find(workspace, item_type, name)]
            if item_id and state.item(project, item_type, name).get("item_id") != item_id
        ]
    except Exception as e:
        return f"could not check the workspace for same-named items: {' '.join(str(e).split())[:200]}"
    if not found:
        return "same-named workspace items: none; `--replace` is not needed"
    listed = ", ".join(f"{item_type} '{name}' (id {item_id})" for item_type, name, item_id in found)
    return (
        f"the workspace already has {listed}; discover and ship refuse to overwrite these; "
        "pass `--replace` to each if overwriting is intended, or change `name`"
    )


def register(command) -> None:
    c = command("init")
    c.defaults(project=None)
    c.arg("--requirement", metavar="ID")
    c.arg("--template")
    c.arg("--model")
    c.arg("--model-workspace")
    c.arg("--param", action="append", default=[], metavar="NAME=VALUE")
    c.arg("--workspace", default="My Workspace")
    c.arg("--connection")
    c.arg("--name")
    c.arg("--force", action="store_true")
    c.arg("--workflow", choices=list(WORKFLOWS), default=WORKFLOWS[0])
    c.arg("--report-template", metavar="ID|NAME")


def invoke(args):
    return run(
        args.project,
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
    )
