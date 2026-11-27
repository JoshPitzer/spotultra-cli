import shutil
from collections.abc import Callable
from pathlib import Path

from .... import config
from ....core import connection, library, raw
from ....core.discovery import probe, render
from ....core.kit import result as kit_result
from ....core.project import DISCOVERY_DIR, MODEL_FILE, PROFILE_FILE, Project, resolve_source
from ....exchange import layout
from .. import discover as discover_cmd
from . import context, messages


def write(root: Path, connection_id: str, stored: dict, connection_type: str, path: str, measured: dict, say: Callable[[str], None]) -> dict:
    names = layout.names()
    record_keys, shown = names["connection_record"], names["result"]
    folder = connection.home(root, connection_id)
    summary = kit_result.profile(measured, library.spec_keys()["discovery"]["columns"]["name"])
    template, reason = probe.choose_template(connection_type, kit_result.formats(measured))
    say(reason)
    params = library.connection_params(template, path) if template else {}
    source_name = context.source_name(root, stored)
    config_given = context.template_config(template, params) if template else {}
    project = Project(folder, context.project_name(source_name, connection_id), "", config_given, connection_id)
    work = project.work / DISCOVERY_DIR
    work.mkdir(parents=True, exist_ok=True)
    if template:
        discover_cmd.write(project, resolve_source(project), work, summary, say)
        draft = folder / MODEL_FILE
        if draft.is_file():
            shutil.move(str(draft), str(work / names["work_files"]["model_draft"]))
    else:
        (folder / PROFILE_FILE).write_text(render.markdown(project.name, summary))
        (work / names["work_files"]["profile_json"]).write_text(render.to_json(summary))
    tables = len(summary[names["profile_record"]["tables"]])
    profile = {record_keys["profiled_utc"]: config.now(), record_keys["template"]: template, record_keys["params"]: params, record_keys["tables"]: tables}
    raw.write_json(folder / connection.RECORD_FILE, {**raw.read_json(folder / connection.RECORD_FILE), record_keys["profile"]: profile})
    return {
        shown["connection"]: connection_id,
        shown["data_source"]: source_name,
        shown["template"]: template,
        shown["params"]: params,
        shown["profile"]: str(folder / PROFILE_FILE),
        shown["tables"]: tables,
        shown["joins"]: len(summary[names["profile_record"]["joins"]]),
        shown["next"]: messages.texts()["next_discovered"] if template else messages.texts()["kit_no_template"].format(reason=reason),
    }
