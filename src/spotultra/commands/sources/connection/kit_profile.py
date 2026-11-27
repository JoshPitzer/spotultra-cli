from collections.abc import Callable
from pathlib import Path

from .... import config
from ....core import connection, library, raw
from ....core.discovery import joins, probe, render
from ....core.kit import names as kit_names
from ....core.kit import result as kit_result
from ....core.project import DISCOVERY_DIR, PROFILE_FILE, Project, resolve_source
from ....exchange import layout
from .. import discover as discover_cmd
from . import context, messages


def _summary(measured: dict) -> dict:
    return kit_result.profile(measured, library.spec_keys()["discovery"]["columns"]["name"])


def candidates(measured: dict) -> list[tuple]:
    return joins.candidates(_summary(measured)[layout.names()["profile_record"]["tables"]])


def _related(summary: dict, checked: dict, pairs: list[tuple]) -> dict:
    keys, texts = layout.names()["profile_record"], kit_names.messages()["profile"]
    found = {(link[keys["from"]], link[keys["to"]]): held for link, *held in kit_result.joins(checked)}
    measured = [found.get((link[keys["from"]], link[keys["to"]])) for link in joins.links(pairs)]
    contained = [i for i, held in enumerate(measured) if held and held[0]]
    drafted, refused = joins.chosen(pairs, contained, {i: measured[i][3] for i in contained})
    ends = {(link[keys["from"]], link[keys["to"]]): keys["sparse"] in link for link in drafted}
    lines = [line for pair, (whole, line, matched, _) in found.items() if ends.get(pair) is False or (not whole and matched)]
    lines += [texts["join_sparse"].format(line=found[pair][1], floor=joins.floor()) for pair, sparse in ends.items() if sparse]
    lines += [texts["join_refused"][reason].format(line=measured[i][1], floor=joins.floor()) for i, reason in refused.items()]
    return {**summary, keys["joins"]: drafted, keys["notes"]: summary[keys["notes"]] + lines}


def write(root: Path, connection_id: str, stored: dict, connection_type: str, path: str, profiled: dict, say: Callable[[str], None]) -> dict:
    names = layout.names()
    record_keys, shown = names["connection_record"], names["result"]
    folder = connection.home(root, connection_id)
    summary = _related(_summary(profiled), profiled, candidates(profiled))
    template, reason = probe.choose_template(connection_type, kit_result.formats(profiled))
    say(reason)
    params = library.connection_params(template, path) if template else {}
    source_name = context.source_name(root, stored)
    config_given = context.template_config(template, params) if template else {}
    project = Project(folder, context.project_name(source_name, connection_id), "", config_given, connection_id)
    work = project.work / DISCOVERY_DIR
    work.mkdir(parents=True, exist_ok=True)
    if template:
        discover_cmd.write(project, resolve_source(project), work, summary, say, work / names["work_files"]["model_draft"])
    else:
        (folder / PROFILE_FILE).write_text(render.markdown(project.name, summary))
        (work / names["work_files"]["profile_json"]).write_text(render.to_json(summary))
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
    raw.write_json(folder / connection.RECORD_FILE, {**raw.read_json(folder / connection.RECORD_FILE), record_keys["profile"]: profile})
    return {
        shown["connection"]: connection_id,
        shown["data_source"]: source_name,
        shown["template"]: template,
        shown["params"]: params,
        shown["profile"]: str(folder / PROFILE_FILE),
        shown["status"]: status,
        shown["tables"]: tables,
        shown["joins"]: len(summary[names["profile_record"]["joins"]]),
        shown["next"]: messages.texts()["next_discovered"] if template else messages.texts()["kit_no_template"].format(reason=reason),
    }
