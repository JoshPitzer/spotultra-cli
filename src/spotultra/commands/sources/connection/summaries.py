from pathlib import Path

from ....core import connection, library, raw
from ....core.kit import result as kit_result
from ....exchange import layout


def listing(root: Path) -> list[dict]:
    keys = layout.names()["catalog_report"]
    return [
        {
            **c,
            keys["templates"]: library.templates_for(c.get(keys["type"])),
            keys["probe"]: _probe_summary(root, c[keys["connection"]]),
            keys["profile"]: _profile_summary(root, c[keys["connection"]]),
        }
        for c in connection.listing(root)
    ]


def _probe_summary(root: Path, connection_id: str) -> dict | None:
    keys = layout.names()["connection_record"]
    path = connection.home(root, connection_id) / connection.RECORD_FILE
    info = (raw.read_json(path).get(keys["probe"]) if path.is_file() else None) or None
    shown = [keys[name] for name in ("format", "formats", "template", "reason", "datasets")]
    return {k: info.get(k) for k in shown} if info else None


def profile_choice(root: Path, connection_id: str) -> dict:
    keys = layout.names()["connection_record"]
    path = connection.home(root, connection_id) / connection.RECORD_FILE
    found = raw.read_json(path) if path.is_file() else {}
    profile, probe = found.get(keys["profile"]) or {}, found.get(keys["probe"]) or {}
    found = {keys["template"]: profile.get(keys["template"]) or probe.get(keys["template"]), keys["reason"]: probe.get(keys["reason"])}
    return {k: v for k, v in found.items() if v}


def profile_state(root: Path, connection_id: str) -> dict:
    found = kit_result.recorded(connection.profile(root, connection_id))
    return {layout.names()["catalog_report"]["profile_status"]: found} if found else {}


def _profile_summary(root: Path, connection_id: str) -> dict | None:
    if not profiled(root, connection_id):
        return None
    keys = layout.names()["connection_record"]
    info = connection.profile(root, connection_id)
    shown = [keys[name] for name in ("status", "template", "params", "source_file")]
    return {keys["profiled_utc"]: info.get(keys["profiled_utc"]), **{k: info[k] for k in shown if k in info}}


def profiled(root: Path, connection_id: str) -> bool:
    return connection.profiled(root, connection_id)
