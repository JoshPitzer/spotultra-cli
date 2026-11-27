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


def _activity(kind: str, round_no: int, previous: str | None, objects: dict) -> dict:
    p = names.pipeline()
    depends = [] if previous is None else [filled(p["depends_on"], {"PREVIOUS": previous})]
    found = filled(p["activities"][kind], {**objects, "DEPENDS_ON": depends})
    return filled(found, {"NAME": p["names"][kind].format(round=round_no), "ROUND": str(round_no), "ASK": p["names"]["ask"].format(round=round_no)})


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
    source_slot = filled(slot, given)
    sink = p["sinks"][source[keys["sink"]]]
    linked = filled(p["linked_service"], {"WORKSPACE_ID": ids[keys["workspace"]], "LAKEHOUSE_ID": ids[keys["lakehouse"]], "ROOT_FOLDER": p["root_folder"]})
    objects = {"LINKED_SERVICE": linked, "POLICY": filled(p["policy"], {"ACTIVITY_TIMEOUT": p["activity_timeout"]})}
    activities = [_activity("step", 0, None, objects)]
    for round_no in range(1, p["rounds"] + 1):
        ask = _activity("ask", round_no, activities[-1]["name"], objects)
        copied = _activity("copy", round_no, None, {**objects, "SOURCE_SLOT": source_slot, "SINK": sink["sink"], "TRANSLATOR": sink["translator"]})
        each = _activity("each", round_no, ask["name"], {**objects, "COPY": copied})
        activities += [ask, each, _activity("step", round_no, each["name"], objects)]
    layout = kit["layout"]
    content = filled(
        filled(p["pipeline"], {"ACTIVITIES": activities}),
        {
            "NOTEBOOK_ID": ids[keys["notebook"]],
            "WORKSPACE_ID": ids[keys["workspace"]],
            "RUNS_FOLDER": _runs_folder(p["root_folder"]),
            "ANSWERS_FOLDER": layout["answers"],
            "NEXT_FILE": layout["files"]["next"],
            "ANSWER_EXTENSION": kit["answer_extensions"][sink["answer"]],
        },
    )
    text = json.dumps(content, ensure_ascii=False, indent=2)
    left = sorted(set(re.findall(p["token_pattern"], text)))
    if left:
        raise ProjectError(names.messages()["pipeline"]["unfilled"].format(tokens=names.listed(left)))
    return text
