from dataclasses import dataclass

from ...core.model import shape
from ...core.model.semantic import Model
from ...core.project import Project
from ...errors import ProjectError, ServiceError
from ...service import fabric, powerbi

_VIEWS = {
    "tables": 'EVALUATE SELECTCOLUMNS(INFO.VIEW.TABLES(), "Name", [Name], "IsHidden", [IsHidden], "Description", [Description])',
    "columns": (
        'EVALUATE SELECTCOLUMNS(INFO.VIEW.COLUMNS(), "Table", [Table], "Name", [Name], "Type", [Type], "DataType", [DataType], '
        '"IsHidden", [IsHidden], "FormatString", [FormatString], "DisplayFolder", [DisplayFolder], "DataCategory", [DataCategory], '
        '"SummarizeBy", [SummarizeBy], "SortByColumn", [SortByColumn], "Description", [Description])'
    ),
    "measures": (
        'EVALUATE SELECTCOLUMNS(INFO.VIEW.MEASURES(), "Table", [Table], "Name", [Name], "Expression", [Expression], '
        '"FormatString", [FormatString], "DisplayFolder", [DisplayFolder], "IsHidden", [IsHidden], "Description", [Description])'
    ),
    "relationships": (
        'EVALUATE SELECTCOLUMNS(INFO.VIEW.RELATIONSHIPS(), "FromTable", [FromTable], "FromColumn", [FromColumn], "ToTable", [ToTable], '
        '"ToColumn", [ToColumn], "IsActive", [IsActive], "CrossFilteringBehavior", [CrossFilteringBehavior])'
    ),
}


@dataclass(frozen=True)
class ModelTarget:
    workspace_id: str
    model_id: str
    model_name: str


def resolve(project: Project, model_name: str | None = None) -> ModelTarget:
    if project.report_only and model_name is None:
        workspace = fabric.workspace_id(project.model_workspace or project.workspace)
        model_id = fabric.find(workspace, "SemanticModel", project.model)
        if not model_id:
            raise ServiceError(f"semantic model '{project.model}' is not in workspace '{project.model_workspace or project.workspace}'")
        return ModelTarget(workspace, model_id, project.model)
    if model_name is None:
        raise ProjectError("a model name is needed to resolve the deployed model")
    workspace = fabric.workspace_id(project.workspace)
    model_id = fabric.find(workspace, "SemanticModel", model_name)
    if not model_id:
        raise ServiceError(f"semantic model not found: {model_name}")
    return ModelTarget(workspace, model_id, model_name)


def read_table_names(found: ModelTarget) -> list[str]:
    try:
        rows = powerbi.execute_dax(found.workspace_id, found.model_id, _VIEWS["tables"])
    except ServiceError:
        return []
    return [str(r["Name"]) for r in rows if not str(r.get("Name", "")).startswith(shape.GENERATED_TABLES)]


def read_shape(found: ModelTarget) -> Model:
    rows = {}
    for key, query in _VIEWS.items():
        try:
            rows[key] = powerbi.execute_dax(found.workspace_id, found.model_id, query)
        except ServiceError as e:
            raise ServiceError(
                f"could not read the shape of semantic model '{found.model_name}' ({key}): {e}\n"
                "reading a deployed model needs Build permission on it and a model that answers INFO.VIEW queries"
            ) from None
    return shape.from_rows(found.model_name, rows["tables"], rows["columns"], rows["measures"], rows["relationships"])


def refuse_model_commands(project: Project, what: str) -> None:
    if project.report_only:
        where = f"{project.model_workspace or project.workspace} / {project.model}"
        raise ProjectError(f"report project: the semantic model is {where} and is not managed here; {what} belongs to the model's own project")
