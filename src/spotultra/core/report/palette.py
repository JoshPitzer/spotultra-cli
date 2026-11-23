import math
import re
from datetime import date, datetime, timezone
from decimal import Decimal

from ... import config
from ...errors import SpecError
from . import pbir
from .fields import Ref

MESSAGES_PATH = ("messages", "core", "report.yaml")
VALUES_PATH = ("report", "palette.yaml")
PBIR_VALUES_PATH = ("report", "pbir.yaml")
TIME_FORMAT_PATH = ("exchange", "layout.yaml")
PATTERNS_PATH = ("report", "patterns.yaml")
TMDL_PATH = ("formats", "tmdl.yaml")


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["palette"]


def _modes() -> dict:
    return config.data(*VALUES_PATH)["modes"]


def key(ref: Ref) -> str:
    return config.data(*VALUES_PATH)["member_key"].format(entity=ref.entity, prop=ref.prop)


def validate(profile: object) -> dict:
    texts, modes = _texts(), _modes()
    if not isinstance(profile, dict) or profile.get("mode") not in modes.values():
        raise SpecError(texts["mode"])
    mode = profile["mode"]
    allowed = {
        modes["members"]: {"mode", "object", "property", "defaults", "groups", "measures", "series_roles"},
        modes["properties"]: {"mode", "targets"},
        modes["scoped"]: {"mode"},
    }[mode]
    if set(profile) != allowed:
        raise SpecError(texts["exactly"].format(mode=mode, keys=config.listed(sorted(allowed))))
    if mode == modes["members"]:
        if any(not isinstance(profile[name], str) or not profile[name] for name in ("object", "property")):
            raise SpecError(texts["names"])
        for name in ("defaults", "groups", "measures", "series_roles"):
            values = profile[name]
            if not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values) or len(values) != len(set(values)):
                raise SpecError(texts["list"].format(name=name))
        if not profile["defaults"] or not set(profile["series_roles"]) <= set(profile["groups"]):
            raise SpecError(texts["defaults"])
    if mode == modes["properties"]:
        targets = profile["targets"]
        if not isinstance(targets, list) or not targets:
            raise SpecError(texts["targets_list"])
        seen = set()
        for target in targets:
            if not isinstance(target, dict) or set(target) - {"object", "property", "flags"} or not {"object", "property"} <= set(target):
                raise SpecError(texts["targets"])
            if any(not isinstance(target[name], str) or not target[name] for name in ("object", "property")):
                raise SpecError(texts["target_names"])
            identity = target["object"], target["property"]
            if identity in seen:
                raise SpecError(texts["target_pairs"])
            seen.add(identity)
            flags = target.get("flags", {})
            if not isinstance(flags, dict) or any(not isinstance(name, str) or not name for name in flags):
                raise SpecError(texts["flag_names"])
            if target["property"] in flags or any(
                type(value) not in (str, bool, int, float) or (type(value) is float and not math.isfinite(value)) for value in flags.values()
            ):
                raise SpecError(texts["flag_values"])
    return profile


def _measures(refs: dict[str, list[Ref]], roles: list[str]) -> list[Ref]:
    measure = pbir.names()["query"]["measure"]
    return list(dict.fromkeys(ref for role in roles for ref in refs.get(role, []) if ref.kind == measure))


def requirements(refs: dict[str, list[Ref]], profile: dict) -> list[Ref]:
    profile = validate(profile)
    if profile["mode"] != _modes()["members"]:
        return []
    grouping = next((role for role in profile["groups"] if refs.get(role)), None)
    if grouping in profile["series_roles"]:
        found = list(dict.fromkeys(refs[grouping]))
    elif len(_measures(refs, profile["measures"])) > 1:
        return []
    else:
        found = list(dict.fromkeys(refs.get(grouping, [])))
    if len(found) > 1 or any(ref.kind != pbir.names()["query"]["column"] for ref in found):
        raise SpecError(_texts()["grouping"])
    return found


def _literal(value: object, ref: Ref) -> str:
    forms, written = pbir.names()["literals"], config.data(*PBIR_VALUES_PATH)["datetime"]
    times = config.data(*TIME_FORMAT_PATH)["time_format"]
    types = config.data(*TMDL_PATH)["data_types"]
    if value is None:
        return forms["null_value"]
    if ref.type == types["string"] and isinstance(value, str):
        return forms["text"].format(value=value.replace(forms["quote"], forms["quote_escaped"]))
    if ref.type == types["boolean"] and type(value) is bool:
        return forms["true_value"] if value else forms["false_value"]
    if ref.type == types["int64"] and type(value) is int:
        return forms["integer"].format(value=value)
    if ref.type in (types["double"], types["decimal"]) and type(value) in (int, float, Decimal) and math.isfinite(value):
        return (forms["decimal"] if ref.type == types["decimal"] else forms["number"]).format(value=value)
    if ref.type == types["datetime"]:
        try:
            parsed = datetime.fromisoformat(value.replace(times["utc_suffix"], times["utc_offset"])) if isinstance(value, str) else value
            if isinstance(parsed, datetime):
                if parsed.tzinfo is not None:
                    parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
                return forms["datetime"].format(value=parsed.isoformat(timespec=written["timespec"]))
            if isinstance(parsed, date):
                return forms["datetime"].format(value=config.data(*VALUES_PATH)["midnight"].format(date=parsed.isoformat()))
        except ValueError:
            pass
    raise SpecError(_texts()["incompatible"].format(value=value, key=key(ref), type=ref.type))


def _selector(ref: Ref, value: str) -> dict:
    vocab = pbir.names()
    query, selector = vocab["query"], vocab["selector"]
    comparison = {query["comparison_kind"]: 0, query["left"]: ref.field(), query["right"]: {query["literal"]: {query["value"]: value}}}
    return {selector["data"]: [{selector["scope_id"]: {query["comparison"]: comparison}}]}


def _colours(values: list[str]) -> list[str]:
    pattern = config.data(*PATTERNS_PATH)["hex_colour"]
    if not isinstance(values, list) or any(not isinstance(value, str) or re.fullmatch(pattern, value) is None for value in values):
        raise SpecError(_texts()["colours"])
    return [value.upper() for value in values]


def entries(colours: list[str], refs: dict[str, list[Ref]], members: dict[str, list] | None = None, profile: dict | None = None) -> list[dict]:
    profile = validate(profile)
    if profile["mode"] != _modes()["members"]:
        raise SpecError(_texts()["members_mode"])
    colours = _colours(colours)
    if not colours:
        return []
    vocab = pbir.names()
    entry, selected = vocab["objects"]["properties"], vocab["objects"]["selector"]
    metadata, query_ref = vocab["selector"]["metadata"], vocab["projection_values"]["query_ref"]
    found = [{entry: {name: pbir.solid(colours[0]) for name in profile["defaults"]}}]
    if len(colours) == 1:
        return found
    grouped = requirements(refs, profile)
    measures = _measures(refs, profile["measures"])
    if grouped:
        ref = grouped[0]
        values = (members or {}).get(key(ref))
        if not isinstance(values, list):
            raise SpecError(_texts()["members"].format(key=key(ref)))
        literals = list(dict.fromkeys(_literal(value, ref) for value in values))
        index = 0
        for value in literals:
            for measure in measures if len(measures) > 1 else [None]:
                selector = _selector(ref, value)
                if measure is not None:
                    selector[metadata] = query_ref.format(entity=measure.entity, prop=measure.prop)
                found.append({entry: {profile["property"]: pbir.solid(colours[index % len(colours)])}, selected: selector})
                index += 1
        return found
    if not measures:
        raise SpecError(_texts()["panel"])
    for index, ref in enumerate(measures):
        selector = {metadata: query_ref.format(entity=ref.entity, prop=ref.prop)}
        found.append({entry: {profile["property"]: pbir.solid(colours[index % len(colours)])}, selected: selector})
    return found


def objects(colours: list[str], refs: dict[str, list[Ref]], members: dict[str, list] | None, profile: dict) -> dict:
    profile = validate(profile)
    colours = _colours(colours)
    modes = _modes()
    if not colours or profile["mode"] == modes["scoped"]:
        return {}
    if profile["mode"] == modes["properties"]:
        result = {}
        for index, target in enumerate(profile["targets"]):
            properties = pbir.properties(result, target["object"])
            properties[target["property"]] = pbir.solid(colours[index % len(colours)])
            properties.update(pbir.styled(target.get("flags", {})))
        return result
    return {profile["object"]: entries(colours, refs, members, profile)}
