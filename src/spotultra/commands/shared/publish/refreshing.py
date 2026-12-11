from .... import config
from ....core.catalog.layout import MODEL_KIND
from ....core.project import Project
from ....errors import ServiceError
from ....exchange import instructions, layout, outcomes, runs
from .. import state, target


def refresh_ask(found: target.ModelTarget, full_tables: list[str] | None = None) -> runs.Ask:
    request = {layout.tools()["requests"]["refresh"]["full_tables"]: full_tables} if full_tables else None
    return runs.Ask("refresh", found.arguments(), request=request, own=found.own, change=instructions.change("refresh", item=found.model_id))


def changed_policy_tables(project: Project, fingerprints: dict[str, str]) -> list[str]:
    recorded = (state.item(project, MODEL_KIND) or {}).get(layout.names()["records"]["policy_tables"]) or {}
    return sorted(name for name, found in fingerprints.items() if name in recorded and recorded[name] != found)


def refreshed(answer: outcomes.Answers) -> dict:
    files = answer.listing(*layout.item_place("refresh_runs"))
    if files:
        found = answer.answer(*layout.item_place("refresh_runs"), files[-1].name)
        if isinstance(found, dict):
            return found
    return {target.member("refresh_status"): answer.value("status")}


def refresh_succeeded(status) -> bool:
    return status in layout.names()["members"]["refresh_succeeded"]


def record_refresh(project: Project, refresh: dict, kind: str = MODEL_KIND, fingerprints: dict[str, str] | None = None) -> None:
    status = refresh.get(target.member("refresh_status"))
    if refresh_succeeded(status):
        keys = layout.names()["records"]
        recorded = {
            keys["refreshed_at"]: config.now(),
            keys["refresh_id"]: refresh.get(target.member("refresh_id")),
            keys["refresh_request_id"]: refresh.get(target.member("refresh_request")),
            keys["refresh_status"]: status,
            **({keys["policy_tables"]: fingerprints} if fingerprints is not None else {}),
        }
        state.record(project, kind, **recorded)


def completed(result: dict) -> dict:
    if result.get(target.member("refresh_status")) == target.member("refresh_completed"):
        return result
    error = str(result.get(target.member("refresh_error")) or "")
    if instructions.text("refresh_dynamic_marker") in error:
        error += instructions.text("refresh_dynamic")
    raise ServiceError(instructions.text("refresh_failed", status=result.get(target.member("refresh_status")), error=error))
