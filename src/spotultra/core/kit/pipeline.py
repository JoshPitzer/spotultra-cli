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
    source_slot = filled(slot, given)
    sink = p["sinks"][source[keys["sink"]]]
    linked = _fill(p["linked_service"], workspace_id=ids[keys["workspace"]], lakehouse_id=ids[keys["lakehouse"]], root_folder=p["root_folder"])
    objects = {"linked_service": linked, "policy": _fill(p["policy"], activity_timeout=p["activity_timeout"])}
    activities = [_activity("step", 0, None, objects)]
    for round_no in range(1, p["rounds"] + 1):
        ask = _activity("ask", round_no, activities[-1]["name"], objects)
        copied = _activity("copy", round_no, None, {**objects, "source_slot": source_slot, "sink": sink["sink"], "translator": sink["translator"]})
        each = _activity("each", round_no, ask["name"], {**objects, "copy": copied})
        each["dependsOn"][0]["dependencyConditions"] = ["Completed"]
        error_var = p["feedback_variable"].format(round=round_no)
        each["typeProperties"]["activities"].append(_fill(p["copy_error"], copy_name=copied["name"], error_variable=error_var))
        step = _activity("step", round_no, each["name"], objects)
        step["dependsOn"][0]["dependencyConditions"] = ["Completed"]
        step["typeProperties"]["parameters"]["batch_feedback"] = _fill(p["round_feedback"], ask=ask["name"], each_name=each["name"], error_variable=error_var)
        activities += [ask, each, step]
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
    content["properties"]["variables"] = {p["feedback_variable"].format(round=i): {"type": "Array", "defaultValue": []} for i in range(1, p["rounds"] + 1)}
    text = json.dumps(content, ensure_ascii=False, indent=2)
    left = sorted(set(re.findall(p["token_pattern"], text)))
    if left:
        raise ProjectError(names.messages()["pipeline"]["unfilled"].format(tokens=names.listed(left)))
    return text
