import json
from pathlib import Path

from ... import config
from ...core import mcode, naming, pbip, settings
from ...core.model import spec as model_spec
from ...core.model import tmdl
from ...core.model.semantic import Model
from ...core.project import BUILD_DIR, MODEL_FILE, REPORT_FILE, WORK_DIR, Project, fill, resolve_source
from ...core.report import theme as report_theme
from ...core.report import writer as report_writer
from ...errors import ProjectError, ServiceError
from ...service import fabric, powerbi
from . import connect, report_members, state, target


def load_model(project: Project) -> tuple[Model, list[str]]:
    target.refuse_model_commands(project, "model.yaml")
    return model_spec.load(project.path(MODEL_FILE), model_source(project), rules=settings.rules(project.dir, project.requirement, project.report_template))


def model_for_report(project: Project) -> tuple[Model, target.ModelTarget | None]:
    if project.report_only:
        found = target.resolve(project)
        return target.read_shape(found), found
    return load_model(project)[0], None


def parse_model(project: Project) -> tuple[Model, list[str], list[str], dict]:
    return model_spec.parse(project.path(MODEL_FILE), model_source(project), rules=settings.rules(project.dir, project.requirement, project.report_template))


def model_source(project: Project) -> dict | None:
    if not project.source:
        return None
    try:
        resolved = resolve_source(project)
    except ProjectError as e:
        return {"error": str(e)}
    table_m = resolved["table_m"].strip()
    needed = set(mcode.PLACEHOLDER.findall(table_m)) - {"Name"}
    rows = _profile_rows(project)
    template = project.source.get("template", "custom")

    def navigate(reference) -> str:
        if isinstance(reference, dict):
            return fill(table_m, {**({"Item": reference["Name"]} if "Name" in reference else {}), **reference})
        values = {"Name": reference}
        if needed:
            row = rows.get(reference)
            if row is None:
                mapping = ", ".join(f"{k}: ..." for k in sorted(needed | {"Name"}))
                raise ProjectError(
                    f"source '{reference}': the {template} template also needs {sorted(needed)}, which come from discovery; "
                    f"run `spotultra discover` (profile.json keeps them) or write `source: {{{mapping}}}`"
                )
            values = {"Item": reference, **{k: "" if v is None else str(v) for k, v in row.items()}, **values}
        return fill(table_m, values)

    return {"expressions": resolved["expressions"], "navigate": navigate}


def _profile_rows(project: Project) -> dict[str, dict]:
    path = project.path(WORK_DIR) / "discovery" / "profile.json"
    if not path.exists():
        return {}
    try:
        tables = json.loads(path.read_text()).get("tables") or []
    except ValueError:
        return {}
    return {t["name"]: t.get("source") or {"Name": t["name"]} for t in tables}


def build_model(project: Project, loaded: tuple[Model, list[str]] | None = None) -> dict:
    model, warnings = loaded or load_model(project)
    folder = tmdl.write(model, project.path(BUILD_DIR))
    return {
        "folder": str(folder),
        "tables": len(model.tables),
        **model.counts(),
        "relationships": len(model.relationships),
        "warnings": warnings,
    }


def report_palette_members(
    project: Project, spec: dict, model: Model, template: dict, bound: target.ModelTarget | None = None, model_id: str | None = None
) -> dict:
    look = report_theme.Theme.from_data(template["theme"], template["layout"], project.theme)
    template = {**template, "layout": look.layout}
    if not report_members.required(spec, model, template):
        return {}
    try:
        if bound is None:
            if project.report_only:
                bound = target.resolve(project)
            elif model_id:
                bound = target.ModelTarget(fabric.workspace_id(project.workspace), model_id, model.name)
            else:
                bound = target.resolve(project, model.name)
    except ServiceError as error:
        next_step = "check the report project's model/workspace binding" if project.report_only else "deploy and refresh the semantic model first"
        raise ServiceError(f"panel palettes need actual members from the deployed model; {next_step}: {error}") from None
    return report_members.resolve(spec, model, template, lambda query: powerbi.execute_dax(bound.workspace_id, bound.model_id, query))


def build_report(
    project: Project, model_id: str | None = None, workspace_name: str = "", model: Model | None = None, bound: target.ModelTarget | None = None
) -> dict:
    if model is None:
        model, bound = model_for_report(project)
    spec = report_writer.load(project.path(REPORT_FILE))
    if project.report_only:
        spec.setdefault("name", naming.item("report", project.dir, project.name, project.requirement))
    data_source = f"{config.get('cloud', 'powerbi_xmla')}/{workspace_name}"
    template = settings.report_template(project.dir, project.requirement, project.theme, project.report_template)
    members = report_palette_members(project, spec, model, template, bound, model_id)
    result = report_writer.write(
        spec, model, project.path(BUILD_DIR), template, data_source, model_id, project.path(REPORT_FILE), project.theme, palette_members=members
    )
    return {**result, "folder": str(result["folder"])}


def deploy_folder(workspace: str, folder: str | Path, project: Project | None = None, replace: bool = False, model_id: str | None = None) -> dict:
    item_type, name = pbip.identify(Path(folder))
    parts = pbip.parts(Path(folder))
    if item_type == "Report":
        try:
            parts = pbip.bind_for_service(parts, model_id)
        except ValueError as error:
            raise ProjectError(str(error)) from None
    existing = fabric.find(workspace, item_type, name)
    if existing and project is not None and not replace:
        known = state.item(project, item_type, name)
        if known.get("item_id") != existing or known.get("workspace_id") != workspace:
            raise ProjectError(
                f"{item_type} '{name}' already exists in the workspace (id {existing}) and was not deployed from this project; "
                "pass --replace to overwrite it, or rename it in the spec"
            )
    item = fabric.deploy(workspace, item_type, name, parts, existing)
    if project is not None:
        recorded = {"workspace_id": workspace, "item_id": item["id"], "definition_sha256": pbip.digest(parts), "deployed_at": state.now()}
        if item_type == "SemanticModel":
            recorded.update(refresh_id=None, refresh_request_id=None)
        state.record(project, item_type, name, **recorded)
    return item


def deploy_model(project: Project, refresh: bool = True, replace: bool = False, built: dict | None = None) -> dict:
    built = built or build_model(project)
    workspace = fabric.workspace_id(project.workspace)
    item = deploy_folder(workspace, built["folder"], project, replace)
    result = {
        "model": item["name"],
        "id": item["id"],
        "created": item["created"],
        "tables": built["tables"],
        "measures": built["measures"],
        **({"card_companions": built["card_companions"]} if "card_companions" in built else {}),
        "warnings": built["warnings"],
    }
    result["connections"] = connect.bind(workspace, item["id"], project.connection)
    state.record(project, "SemanticModel", item["name"], connection_setting=project.connection, connection_ids=connect.bound_ids(result["connections"]))
    if refresh:
        result["refresh"] = powerbi.refresh(workspace, item["id"])
        record_refresh(project, item["name"], result["refresh"])
    return result


def record_refresh(project: Project, name: str, refresh: dict) -> None:
    if refresh.get("status") == "Completed":
        state.record(project, "SemanticModel", name, refreshed_at=state.now(), refresh_id=refresh.get("id"), refresh_request_id=refresh.get("requestId"))


def deploy_report(project: Project, replace: bool = False) -> dict:
    workspace = fabric.workspace_id(project.workspace)
    model, found = model_for_report(project)
    if found is None:
        model_id = fabric.find(workspace, "SemanticModel", model.name)
        if not model_id:
            raise ServiceError(f"semantic model '{model.name}' is not deployed; run `spotultra model deploy` first")
        found = target.ModelTarget(workspace, model_id, model.name)
    built = build_report(project, found.model_id, fabric.workspace_name(found.workspace_id), model, found)
    item = deploy_folder(workspace, built["folder"], project, replace, found.model_id)
    model_id = found.model_id
    state.record(project, "Report", item["name"], model_id=model_id)
    return {
        "report": item["name"],
        "id": item["id"],
        "created": item["created"],
        "pages": built["pages"],
        "visuals": built["visuals"],
        "url": powerbi.report_url(workspace, item["id"]),
    }


def deploy_all(project: Project, replace: bool = False) -> dict:
    target.refuse_model_commands(project, "deploy")
    return {"model": deploy_model(project, replace=replace)}


def deployed(project: Project, model: str | None) -> tuple[str, str]:
    found = target.resolve(project, None if project.report_only and model is None else (model or load_model(project)[0].name))
    return found.workspace_id, found.model_id


def connection_plan(project: Project, model: str | None = None) -> list[dict]:
    workspace, model_id = deployed(project, model)
    return [vars(m) for m in connect.plan(workspace, model_id, project.connection)]
