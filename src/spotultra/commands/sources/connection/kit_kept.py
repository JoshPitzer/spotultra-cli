from pathlib import Path

from ....core import connection
from ....core.kit import names as kit_names
from ....core.kit import request
from ....errors import ProjectError, SpecError
from ....exchange import layout
from . import kit_route, kit_state, messages


def left(root: Path, connection_id: str, stored: dict) -> list[str]:
    texts, kinds = messages.texts(), kit_names.route()["kinds"]
    records, keys = layout.names()["records"], layout.names()["connection_record"]
    found = []
    pipeline = kit_state.item(kit_state.connection_path(root, connection_id), kinds["pipeline"])
    if pipeline.get(records["item_id"]):
        found.append(texts["pipeline_left"].format(item=pipeline[records["item_id"]], workspace=pipeline.get(records["workspace_id"])))
    lakehouse = kit_state.item(kit_state.path(root), kinds["lakehouse"])
    profile = stored.get(keys["profile"]) or {}
    if not lakehouse.get(records["item_id"]) or keys["status"] not in profile or profile.get(keys["model_id"]):
        return found
    place = {"item": lakehouse[records["item_id"]], "workspace": lakehouse.get(records["workspace_id"])}
    kind, path = connection.details(stored)
    found.append(texts["profile_left"].format(path=request.stored_profile(str(kind or ""), connection_id), **place))
    shortcut = _shortcut(root, connection_id, str(kind or ""), str(path or ""))
    if shortcut:
        found.append(texts["shortcut_left"].format(path=shortcut, **place))
    return found


def _shortcut(root: Path, connection_id: str, kind: str, path: str) -> str | None:
    try:
        read, target = kit_route.reached(root, kit_route.checked_entry(root, kind), connection_id, kind, path)
    except (ProjectError, SpecError):
        return None
    return read if target is not None else None
