from dataclasses import dataclass

from ... import config
from ...core.catalog.layout import NAMING_KINDS
from ...core.model import shape
from ...core.model.semantic import Model
from ...core.project import Project, is_guid
from ...errors import ProjectError, ServiceError
from ...exchange import instructions, layout, outcomes, runs
from . import state

MODEL_KIND = NAMING_KINDS[0]
MESSAGES = ("messages", "shared.yaml")


def member(key: str) -> str:
    return str(layout.names()["members"][key])


@dataclass(frozen=True)
class ModelTarget:
    workspace_id: str
    model_id: str
    own: str | None = None

    def arguments(self) -> dict:
        return {"workspace": self.workspace_id, "item": self.model_id}


def own(project: Project, kind: str = MODEL_KIND) -> ModelTarget | None:
    found = state.item(project, kind)
    keys = layout.names()["records"]
    if not found.get(keys["item_id"]) or not found.get(keys["workspace_id"]):
        return None
    return ModelTarget(str(found[keys["workspace_id"]]), str(found[keys["item_id"]]), kind)


def resolve(project: Project, model: str | None = None) -> ModelTarget:
    if model is not None:
        if not is_guid(model):
            raise ProjectError(
                instructions.text(
                    "not_guid", where=instructions.option("model"), key=instructions.option("model"), value=model, what=layout.texts()["guid_things"]["model"]
                )
            )
        for kind in NAMING_KINDS:
            found = own(project, kind)
            if found is not None and found.model_id == model:
                return found
        return ModelTarget(project.model_workspace or project.workspace if project.report_only else project.workspace, model)
    if project.report_only:
        return ModelTarget(project.model_workspace or project.workspace, str(project.model))
    found = own(project)
    if found is None:
        raise ProjectError(instructions.text("no_model_here", where=project.dir))
    return found


class Work:
    def __init__(self, run: runs.Run, report_project: bool = False):
        self.run, self.report_project = run, report_project
        self.label: str | None = None
        self.labelled = False

    def round(self, asks: list[runs.Ask], wait: str | None = None) -> list[outcomes.Answers]:
        return self.run.round(asks, wait)

    def decide(self, key: str, compute):
        return self.run.decide(key, compute)

    def apply(self, answer: outcomes.Answers, action) -> bool:
        return self.run.apply(answer, action)

    def _label(self, found: ModelTarget) -> runs.Ask | None:
        if not self.report_project or self.labelled:
            return None
        self.labelled = True
        return runs.Ask("model", found.arguments(), own=found.own)

    def _take(self, answer: outcomes.Answers) -> None:
        found = answer.answer(*layout.item_place("model")) or {}
        self.label = str(found.get(member("model_name")) or "") or None

    def labelled_round(self, found: ModelTarget, asks: list[runs.Ask]) -> list[outcomes.Answers]:
        label = self._label(found)
        answers = self.round([*([label] if label else []), *asks])
        if label:
            self._take(answers[0])
            return answers[1:]
        return answers

    def shape(self, found: ModelTarget, also: list[runs.Ask] | None = None) -> tuple[Model, list[outcomes.Answers]]:
        label = self._label(found)
        answers = self.round([runs.Ask("shape", found.arguments(), own=found.own), *([label] if label else []), *(also or [])])
        if label:
            self._take(answers[1])
        name = self.label or found.model_id
        rows = {}
        for key, file in layout.names()["shape"].items():
            try:
                rows[key] = answers[0].answer(*layout.item_place("shape"), file) or []
            except ServiceError as e:
                raise ServiceError(instructions.text("shape_unreadable", name=name, key=key, error=e)) from None
        model = shape.from_rows(name, rows["tables"], rows["columns"], rows["measures"], rows["relationships"])
        return model, answers[2 if label else 1 :]


def workspace_ask(workspace: str) -> runs.Ask:
    return runs.Ask("workspace", {"workspace": workspace})


def workspace_name(answer: outcomes.Answers) -> str:
    found = answer.answer(layout.names()["downloads"]["workspace"]) or {}
    return str(found.get(member("workspace_name")) or "")


def table_names(found: Model) -> list[str]:
    return [t.name for t in found.tables if not t.name.startswith(shape.GENERATED_TABLES)]


def refuse_model_commands(project: Project, what: str) -> None:
    if project.report_only:
        texts = config.data(*MESSAGES)["target"]
        where = texts["model_place"].format(workspace=project.model_workspace or project.workspace, model=project.model)
        raise ProjectError(texts["not_managed"].format(where=where, what=what))
