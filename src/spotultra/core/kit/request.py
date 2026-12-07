import hashlib
import json
import uuid

from .. import library
from . import names


def run_id(connection_id: str, step: str) -> str:
    return names.route()["passes"][step].format(connection=connection_id)


def lakehouse_path(workspace: str, lakehouse: str, relative: str) -> str:
    layout, keys = names.kit_settings()["layout"], names.route()["request"]
    root = layout["onelake_root"].format_map({keys["workspace_id"]: workspace, keys["lakehouse_id"]: lakehouse})
    return root + layout["separator"] + relative


def stored_profile(connection_type: str, connection_id: str) -> str:
    layout = names.kit_settings()["layout"]
    profiles = layout["profiles"]
    return layout["separator"].join([profiles["folder"], profiles["source"].format(type=connection_type, connection=connection_id)])


def payload_folder(kit_run: str) -> str:
    payloads = names.route()["payloads"]
    return payloads["request"].format(digest=_digest(kit_run, payloads["request_digest_chars"]))


def request_file(kit_run: str) -> str:
    return names.route()["lakehouse"]["request"].format(run_id=kit_run)


def source_request_file(kit_run: str, body: dict) -> str:
    place = names.route()["lakehouse"]
    return place["source_request"].format(run_id=kit_run, digest=_digest(json.dumps(body, sort_keys=True), place["digest_hex_chars"]))


def _digest(text: str, chars: int) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:chars]


def result_file(kit_run: str) -> str:
    return _run_file(kit_run, names.route()["lakehouse"]["result"])


def error_file(kit_run: str) -> str:
    return _run_file(kit_run, names.route()["lakehouse"]["error"])


def _run_file(kit_run: str, key: str) -> str:
    layout = names.kit_settings()["layout"]
    return layout["runs"].format(run_id=kit_run) + layout["separator"] + layout["files"][key]


def store(connection: str, name: str, details: dict, contents: list[str]) -> dict:
    keys = names.route()["request"]
    return {keys["connection"]: connection, keys["name"]: name, keys["details"]: details, keys["contents"]: contents}


def body(
    kit_run: str,
    workspace: str,
    lakehouse: str,
    source: str,
    read: str,
    run_settings: dict,
    held: dict,
    size_only: bool,
    refresh: bool = False,
    joins: list[dict] | None = None,
    *,
    probe: dict,
) -> dict:
    rules = names.route()
    keys, chosen = rules["request"], rules["settings"]
    measured = {keys["measured"]: result_file(run_id(source, rules["measure_pass"]))} if joins is not None else {}
    return {
        keys["run_id"]: kit_run,
        keys["lakehouse"]: {keys["workspace_id"]: workspace, keys["lakehouse_id"]: lakehouse},
        keys["sources"]: [{keys["name"]: source, keys["path"]: read, keys["expand"]: True}],
        **({"file_profiles": run_settings["file_profiles"]} if run_settings.get("file_profiles") else {}),
        keys["datasets"]: {keys["delta_marker"]: probe["delta_marker"], keys["delta_format"]: probe["delta_format"], keys["formats"]: probe["formats"]},
        keys["budget"]: {**run_settings[chosen["budget"]], keys["size_only"]: size_only, keys["joins_only"]: joins is not None},
        keys["options"]: dict(run_settings[chosen["options"]]),
        keys["joins"]: joins or [],
        keys["store"]: held,
        keys["refresh"]: refresh,
        **measured,
    }


def source_body(
    kit_run: str,
    workspace: str,
    lakehouse: str,
    source: dict,
    run_settings: dict,
    sample_rows: int,
    size_only: bool,
    joins: list[dict],
    held: dict,
    refresh: bool,
) -> dict:
    rules = names.route()
    keys, chosen = rules["request"], rules["settings"]
    shown = run_settings[chosen["options"]][keys["listed_values"]]
    return {
        keys["run_id"]: kit_run,
        keys["lakehouse"]: {keys["workspace_id"]: workspace, keys["lakehouse_id"]: lakehouse},
        keys["source"]: source,
        keys["budget"]: {**run_settings[chosen["budget"]], keys["sample_rows"]: sample_rows, keys["size_only"]: size_only},
        keys["options"]: {**run_settings[chosen["options"]], keys["top_values"]: shown, keys["top_values_max_distinct"]: shown},
        keys["joins"]: joins,
        keys["store"]: held,
        keys["refresh"]: refresh,
    }


def join_cap(run_settings: dict) -> int:
    chosen = names.route()["settings"]
    return run_settings[chosen["budget"]][chosen["join_checks"]]


def source_run_id(connection_id: str) -> str:
    passes = names.route()["passes"]
    return passes["source"].format(connection=connection_id, token=uuid.uuid4().hex[: passes["token_hex_chars"]])


def join_checks(pairs: list[tuple], origin: str = "suggested") -> list[dict]:
    keys, name = names.route()["request"], library.exchange_names()["profile_record"]["name"]
    origin = names.kit_settings()["relationships"]["origins"][origin]
    return [
        {keys["from"]: t[name], keys["to"]: kt[name], keys["from_columns"]: [c[name]], keys["to_columns"]: [kc[name]], keys["origin"]: origin}
        for t, c, kt, kc, _ in pairs
    ]


def run_settings(discovery: dict) -> dict:
    return discovery[names.route()["settings"]["section"]]


def flat_settings(discovery: dict) -> dict:
    chosen, held = names.route()["settings"], run_settings(discovery)
    return {**held[chosen["budget"]], **held[chosen["options"]]}


def _sections() -> tuple[str, str]:
    chosen = names.route()["settings"]
    return chosen["budget"], chosen["options"]


def missing(given: dict, shipped: dict) -> list[str]:
    form = names.route()["settings"]["path"]
    return [form.format(section=s, key=key) for s in _sections() for key in shipped.get(s) or {} if key not in (given.get(s) or {})]


def kept(given: dict, shipped: dict) -> dict:
    selected = {s: {key: (given.get(s) or {})[key] for key in shipped.get(s) or {}} for s in _sections()}
    budget, _ = _sections()
    if "request_bytes" in given.get(budget, {}):
        selected[budget]["request_bytes"] = given[budget]["request_bytes"]
    return selected
