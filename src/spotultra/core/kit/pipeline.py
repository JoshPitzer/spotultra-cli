import copy
import json
import re

from ...errors import ProjectError
from . import names


def _token(name: str) -> str:
    return names.pipeline()["token"].format(name=name)


def filled(value, tokens: dict):
    if isinstance(value, dict):
        dropped = {_token(name) for name, given in tokens.items() if given is None}
        return {key: filled(inner, tokens) for key, inner in value.items() if not (isinstance(inner, str) and inner in dropped)}
    if isinstance(value, list):
        return [filled(inner, tokens) for inner in value]
    if not isinstance(value, str):
        return value
    whole = {_token(name): name for name in tokens}
    if value in whole:
        name = whole[value]
        return filled(copy.deepcopy(tokens[name]), {other: given for other, given in tokens.items() if other != name})
    for name, given in tokens.items():
        if isinstance(given, (str, int)):
            value = value.replace(_token(name), str(given))
    return value


def _fill(value, **fields):
    tokens = names.pipeline()["markers"]
    return filled(value, {tokens[name]: given for name, given in fields.items()})


def _activity(kind: str, round_no: int, previous: str | None, objects: dict) -> dict:
    p = names.pipeline()
    depends = [] if previous is None else [_fill(p["depends_on"], previous=previous)]
    found = _fill(p["activities"][kind], **objects, depends_on=depends)
    return _fill(found, name=p["names"][kind].format(round=round_no), round=str(round_no), ask=p["names"]["ask"].format(round=round_no))


def _runs_folder(root_folder: str) -> str:
    layout = names.kit_settings()["layout"]
    prefix = layout["runs"].format(run_id="").rstrip(layout["separator"])
    return prefix.removeprefix(root_folder + layout["separator"])


def definition(slot: dict, source: dict, ids: dict, slot_values: dict) -> str:
    p, kit = names.pipeline(), names.kit_settings()
    keys, tokens = names.route()["source"], p["slot_tokens"]
    given = {
        **slot_values,
        tokens["connection"]: ids[keys["connection"]],
        tokens["isolation"]: source.get(keys["isolation_level"]) or None,
        tokens["timeout"]: p["query_timeout"],
    }
    if source.get("style") == kit["protocol_style"]:
        if slot != kit["protocol_slot"]:
            raise ProjectError(names.messages()["pipeline"]["protocol_slot"])
        slot = p["http_get_slot"]
    methods = set()
    if source.get("style") == kit["adapter_style"] and source["transport"] == "http":
        binding = kit["adapter_transports"]["http"]
        if slot != binding["slot"] or source["sink"] != binding["sink"]:
            raise ProjectError(names.messages()["pipeline"]["protocol_slot"])
        methods = set(source["methods"].values())
        if not methods or methods - {"GET", "POST"}:
            raise ProjectError(names.messages()["pipeline"]["protocol_slot"])
        slot = copy.deepcopy(p["http_get_slot"])
        if methods == {"POST"}:
            slot["storeSettings"].update(p["http_post_read"])
    source_slot = filled(slot, given)
    sink = p["sinks"][source[keys["sink"]]]
    linked = _fill(p["linked_service"], workspace_id=ids[keys["workspace"]], lakehouse_id=ids[keys["lakehouse"]], root_folder=p["root_folder"])
    objects = {"linked_service": linked, "policy": _fill(p["policy"], activity_timeout=p["activity_timeout"])}
    activities = [_activity("step", 0, None, objects)]
    for round_no in range(1, p["rounds"] + 1):
        ask = _activity("ask", round_no, activities[-1]["name"], objects)
        copied = _activity("copy", round_no, None, {**objects, "source_slot": source_slot, "sink": sink["sink"], "translator": sink["translator"]})
        if methods == {"GET", "POST"}:
            post = copy.deepcopy(copied)
            post["name"] += p["post_suffix"]
            post["typeProperties"]["source"]["storeSettings"].update(p["http_post_read"])
            copied = _fill(p["http_method_branch"], name=p["http_method_name"].format(round=round_no), get_copy=copied, post_copy=post)
        each = _activity("each", round_no, ask["name"], {**objects, "copy": copied})
        activities += [ask, each, _activity("step", round_no, each["name"], objects)]
    layout = kit["layout"]
    content = _fill(
        _fill(p["pipeline"], activities=activities),
        notebook_id=ids[keys["notebook"]],
        workspace_id=ids[keys["workspace"]],
        runs_folder=_runs_folder(p["root_folder"]),
        answers_folder=layout["answers"],
        next_file=layout["files"]["next"],
        answer_extension=kit["answer_extensions"][sink["answer"]],
    )
    text = json.dumps(content, ensure_ascii=False, indent=2)
    left = sorted(set(re.findall(p["token_pattern"], text)))
    if left:
        raise ProjectError(names.messages()["pipeline"]["unfilled"].format(tokens=names.listed(left)))
    return text
