from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

from .... import config
from ....core import connection, library, raw
from ....core.discovery import probe
from ....core.kit import names as kit_names
from ....core.kit import result as kit_result
from ....core.project import DISCOVERY_DIR, PROFILE_FILE, Project, resolve_source
from ....exchange import layout
from .. import publication
from . import context, messages


def write(
    root: Path,
    connection_id: str,
    stored: dict,
    connection_type: str,
    path: str,
    profiled: dict,
    summary: dict,
    say: Callable[[str], None],
    after_record: Callable[[], None] | None = None,
) -> dict:
    names = layout.names()
    record_keys, shown = names["connection_record"], names["result"]
    folder = connection.home(root, connection_id)
    templates = library.sources()
    template, reason = probe.choose_template(connection_type, kit_result.formats(profiled), templates=templates)
    say(reason)
    params = library.connection_params(template, path) if template else {}
    source_name = context.source_name(root, stored)
    config_given = context.template_config(template, params) if template else {}
    project = Project(folder, context.project_name(source_name, connection_id), "", config_given, connection_id, catalog=root)
    work = project.work / DISCOVERY_DIR
    draft_path = work / names["work_files"]["model_draft"]
    tables = len(summary[names["profile_record"]["tables"]])
    status, tried = kit_result.status(profiled), kit_result.attempt(profiled)
    if tried and tried[kit_names.route()["result"]["status"]] == status:
        earlier = kit_result.stored(profiled)[kit_names.route()["result"]["refreshed"]]
        say(messages.texts()["kit_kept"].format(refreshed=earlier, status=status))
    profile = {
        record_keys["profiled_utc"]: config.now(),
        record_keys["status"]: status,
        record_keys["template"]: template,
        record_keys["params"]: params,
        record_keys["tables"]: tables,
    }
    identity = kit_names.kit_settings()["inventory_provenance"]
    if identity["field"] in profiled:
        profile[identity["field"]] = profiled[identity["field"]]
    with ExitStack() as transaction:
        if template:
            publication.write(
                project,
                resolve_source(project, templates=templates),
                work,
                summary,
                say,
                draft_path,
                transaction=transaction,
                **publication.draft_inputs(project),
            )
        else:
            publication.without_draft(project, work, summary, draft_path, transaction)
        record = folder / connection.RECORD_FILE
        transaction.enter_context(publication.restore_on_error(record))
        raw.write_json(record, {**raw.read_json(record), record_keys["profile"]: profile})
        if after_record is not None:
            after_record()
    return {
        shown["connection"]: connection_id,
        shown["data_source"]: source_name,
        shown["template"]: template,
        shown["params"]: params,
        shown["profile"]: str(folder / PROFILE_FILE),
        **({"documented_relationships": summary["documented_relationships"]} if "documented_relationships" in summary else {}),
        shown["status"]: status,
        shown["tables"]: tables,
        shown["joins"]: len(summary[names["profile_record"]["joins"]]),
        shown["next"]: messages.texts()["next_discovered"] if template else messages.texts()["kit_no_template"].format(reason=reason),
    }
