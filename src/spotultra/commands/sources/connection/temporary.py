from ....core.project import Project
from ....errors import ServiceError, SpotUltraError
from ....exchange import outcomes
from ...shared import state, target
from ...shared.publish import removal
from . import messages


def delete(project: Project, work: target.Work, found: target.ModelTarget) -> bool:
    [removed] = work.round([removal.delete_ask(target.ModelTarget(found.workspace_id, found.model_id))])
    gone = removed.failure is not None and outcomes.is_error(removed.reply or {}, "item_not_found")
    if removed.failure is not None and not gone:
        raise removed.failure
    work.apply(removed, lambda: state.forget_kind(project, str(found.own)))
    return not gone


def failed(project: Project, work: target.Work, kind: str, error: ServiceError) -> ServiceError:
    found = target.own(project, kind)
    if found is None or found.workspace_id != project.workspace:
        return error
    texts = messages.texts()
    shown = {"error": error, "kind": kind, "model": found.model_id, "workspace": found.workspace_id, "connection": project.connection}
    try:
        deleted = delete(project, work, found)
    except SpotUltraError as cause:
        return ServiceError(texts["temporary_left"].format(**shown, cause=cause))
    return ServiceError(texts["temporary_deleted"].format(**shown)) if deleted else error
