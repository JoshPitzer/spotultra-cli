import copy
import json
import re

from spotultra_source_adapters.runtime import binding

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


def _managed_source(transport, source, phase, pipeline, values, connection):
    template = transport.copy_source(source["connector"], source["methods"][phase], pipeline)
    if not isinstance(template, dict):
        raise ProjectError(names.messages()["pipeline"]["protocol_slot"])
    result = filled(template, values)
    dataset = result.get("datasetSettings")
    if not isinstance(dataset, dict) or any(
        key in dataset or key in result for key in ("linkedService", "linkedServiceName", "externalReferences", "connection")
    ):
        raise ProjectError(names.messages()["pipeline"]["protocol_slot"])
    dataset["externalReferences"] = {"connection": connection}
    return result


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
    measure_source = None
    if source.get("style") == kit["adapter_style"]:
        transport, _ = binding(source["transport"], source["release_identity"]["binding_sha256"])
        if slot != {"transport": transport.SLOT} or source["sink"] != transport.SINK:
            raise ProjectError(names.messages()["pipeline"]["protocol_slot"])

        source_slot = _managed_source(transport, source, "inventory", p, given, ids[keys["connection"]])
        if source["methods"]["row_count"] != source["methods"]["inventory"]:
            measure_source = _managed_source(transport, source, "row_count", p, given, ids[keys["connection"]])
    else:
        source_slot = filled(slot, given)
    sink = p["sinks"][source[keys["sink"]]]
    linked = _fill(p["linked_service"], workspace_id=ids[keys["workspace"]], lakehouse_id=ids[keys["lakehouse"]], root_folder=p["root_folder"])
    objects = {"linked_service": linked, "policy": _fill(p["policy"], activity_timeout=p["activity_timeout"])}
    activities = [_activity("step", 0, None, objects)]
    for round_no in range(1, p["rounds"] + 1):
        ask = _activity("ask", round_no, activities[-1]["name"], objects)
        copied = _activity("copy", round_no, None, {**objects, "source_slot": source_slot, "sink": sink["sink"], "translator": sink["translator"]})
        if measure_source is not None:
            measure_copy = copy.deepcopy(copied)
            measure_copy["name"] += p["measure_suffix"]
            measure_copy["typeProperties"]["source"] = measure_source
            copied = _fill(p["read_phase_branch"], name=p["read_phase_name"].format(round=round_no), inventory_copy=copied, measure_copy=measure_copy)
        each = _activity("each", round_no, ask["name"], {**objects, "copy": copied})
        each["dependsOn"][0]["dependencyConditions"] = ["Completed"]
        error_var = p["feedback_variable"].format(round=round_no)
        handlers = copied["typeProperties"]
        branches = (handlers["ifTrueActivities"], handlers["ifFalseActivities"]) if measure_source is not None else (each["typeProperties"]["activities"],)
        for branch in branches:
            branch.append(_fill(p["copy_error"], copy_name=branch[0]["name"], error_variable=error_var))
        if measure_source is not None:
            each["typeProperties"]["activities"] = [copied]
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
