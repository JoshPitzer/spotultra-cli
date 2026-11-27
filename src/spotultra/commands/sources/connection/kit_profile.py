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


def _summary(measured: dict, planned: bool = False) -> dict:
    return kit_result.profile(measured, library.spec_keys()["discovery"]["columns"]["name"], planned)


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


def related(profiled: dict) -> dict:
    return _related(_summary(profiled), profiled, candidates(profiled))


def _child(pair: tuple) -> tuple[str, str]:
    name = layout.names()["profile_record"]["name"]
    return pair[0][name], pair[1][name]


def _declared(result: dict) -> list[dict]:
    j, origins = kit_names.route()["result"]["join"], kit_names.kit_settings()["relationships"]["origins"]
    return [row for row in result.get(kit_names.route()["result"]["joins"]) or [] if row.get(j["origin"]) == origins["declared"]]


def _undeclared(result: dict, pairs: list[tuple]) -> list[tuple]:
    j = kit_names.route()["result"]["join"]
    declared = {(row[j["from"]], str(row[j["from_columns"]])) for row in _declared(result)}
    return [pair for pair in pairs if _child(pair) not in declared]


def _declared_pairs(summary: dict, result: dict) -> list[tuple]:
    keys, j = layout.names()["profile_record"], kit_names.route()["result"]["join"]
    tables = {t[keys["name"]]: t for t in summary[keys["tables"]]}

    def column(table: str, name: str) -> tuple[dict, dict] | None:
        t = tables.get(table)
        c = next((c for c in t[keys["columns"]] if c[keys["name"]] == name), None) if t else None
        return (t, c) if c else None

    ends = [
        (column(row[j["from"]], str(row[j["from_columns"]])), column(row[j["to"]], str(row[j["to_columns"]])))
        for row in _declared(result)
        if kit_result.single_column(row)
    ]
    return [(*child, *parent, 0) for child, parent in ends if child and parent]


def _with_declared_keys(planned: dict, summary: dict) -> list[dict]:
    record, k = layout.names()["profile_record"], kit_names.route()["result"]["key"]
    declared = {(row[k["source"]], str(row[k["columns"]])) for row in planned.get(kit_names.route()["result"]["keys"]) or []}
    return [
        {
            **t,
            record["columns"]: [
                {**c, record["distinct"]: t[record["rows"]] if (t[record["name"]], c[record["name"]]) in declared else None} for c in t[record["columns"]]
            ],
        }
        for t in summary[record["tables"]]
    ]


def planned_pairs(planned: dict, cap: int) -> tuple[list[tuple], int]:
    pairs = _undeclared(planned, joins.candidates(_with_declared_keys(planned, _summary(planned, planned=True)), database=True))
    return pairs[:cap], max(len(pairs) - cap, 0)


def source_related(profiled: dict, left: int, cap: int) -> dict:
    keys, texts = layout.names()["profile_record"], kit_names.messages()["profile"]
    summary = _summary(profiled)
    pairs = _undeclared(profiled, joins.candidates(summary[keys["tables"]], database=True)) + _declared_pairs(summary, profiled)
    found = _related(summary, profiled, pairs)
    held = {(link[keys["from"]], link[keys["to"]]) for link in joins.links(pairs)}
    ruled = [
        texts["join_ruled_out"].format(line=line)
        for link, whole, line, *_ in kit_result.joins(profiled)
        if whole and (link[keys["from"]], link[keys["to"]]) not in held
    ]
    enforced, capped = kit_result.enforced(profiled), [texts["check_capped"].format(count=left, cap=cap)] if left else []
    lines = [line for _, line in enforced] + ruled + kit_result.unchecked(profiled) + capped
    return {
        **found,
        keys["joins"]: [link for link, _ in enforced if link and (link[keys["from"]], link[keys["to"]]) in held] + found[keys["joins"]],
        keys["notes"]: found[keys["notes"]] + lines,
    }


def write(root: Path, connection_id: str, stored: dict, connection_type: str, path: str, profiled: dict, summary: dict, say: Callable[[str], None]) -> dict:
    names = layout.names()
    record_keys, shown = names["connection_record"], names["result"]
    folder = connection.home(root, connection_id)
    template, reason = probe.choose_template(connection_type, kit_result.formats(profiled))
    say(reason)
    params = library.connection_params(template, path) if template else {}
    source_name = context.source_name(root, stored)
    config_given = context.template_config(template, params) if template else {}
    project = Project(folder, context.project_name(source_name, connection_id), "", config_given, connection_id)
    work = project.work / DISCOVERY_DIR
    work.mkdir(parents=True, exist_ok=True)
    draft_path = work / names["work_files"]["model_draft"]
    if template:
        discover_cmd.write(project, resolve_source(project), work, summary, say, draft_path)
    else:
        (folder / PROFILE_FILE).write_text(render.markdown(project.name, summary))
        (work / names["work_files"]["profile_json"]).write_text(render.to_json(summary))
        draft_path.unlink(missing_ok=True)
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
