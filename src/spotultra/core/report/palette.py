import math
import re
from datetime import date, datetime, timezone
from decimal import Decimal

from ... import config
from ...errors import SpecError
from . import pbir
from .fields import Ref

MESSAGES_PATH = ("messages", "core", "report.yaml")


def key(ref: Ref) -> str:
    return f"{ref.entity}[{ref.prop}]"


def validate(profile: object) -> dict:
    if not isinstance(profile, dict) or profile.get("mode") not in ("members", "properties", "scoped"):
        raise SpecError("visual palette capabilities must be declared in visual authoring YAML definitions with a members, properties or scoped mode")
    mode = profile["mode"]
    allowed = {
        "members": {"mode", "object", "property", "defaults", "groups", "measures", "series_roles"},
        "properties": {"mode", "targets"},
        "scoped": {"mode"},
    }[mode]
    if set(profile) != allowed:
        raise SpecError(config.data(*MESSAGES_PATH)["palette"]["exactly"].format(mode=mode, keys=config.listed(sorted(allowed))))
    if mode == "members":
        if any(not isinstance(profile[name], str) or not profile[name] for name in ("object", "property")):
            raise SpecError("member palette object and property must be nonempty names in visual authoring YAML definitions")
        for name in ("defaults", "groups", "measures", "series_roles"):
            values = profile[name]
            if not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values) or len(values) != len(set(values)):
                raise SpecError(f"member palette {name} must be a list of unique nonempty names in visual authoring YAML definitions")
        if not profile["defaults"] or not set(profile["series_roles"]) <= set(profile["groups"]):
            raise SpecError("member palettes need default properties and series roles drawn from their declared grouping roles")
    if mode == "properties":
        targets = profile["targets"]
        if not isinstance(targets, list) or not targets:
            raise SpecError("property palettes need a nonempty targets list in visual authoring YAML definitions")
        seen = set()
        for target in targets:
            if not isinstance(target, dict) or set(target) - {"object", "property", "flags"} or not {"object", "property"} <= set(target):
                raise SpecError("palette targets state object, property and optional flags in visual authoring YAML definitions")
            if any(not isinstance(target[name], str) or not target[name] for name in ("object", "property")):
                raise SpecError("palette target object and property must be nonempty names")
            identity = target["object"], target["property"]
            if identity in seen:
                raise SpecError("palette targets must identify unique object/property pairs")
            seen.add(identity)
            flags = target.get("flags", {})
            if not isinstance(flags, dict) or any(not isinstance(name, str) or not name for name in flags):
                raise SpecError("palette target flags must map nonempty property names to literal values")
            if target["property"] in flags or any(
                type(value) not in (str, bool, int, float) or (type(value) is float and not math.isfinite(value)) for value in flags.values()
            ):
                raise SpecError("palette target flags must contain literal values and cannot replace the palette property")
    return profile


def _measures(refs: dict[str, list[Ref]], roles: list[str]) -> list[Ref]:
    return list(dict.fromkeys(ref for role in roles for ref in refs.get(role, []) if ref.kind == "Measure"))


def requirements(refs: dict[str, list[Ref]], profile: dict) -> list[Ref]:
    profile = validate(profile)
    if profile["mode"] != "members":
        return []
    grouping = next((role for role in profile["groups"] if refs.get(role)), None)
    if grouping in profile["series_roles"]:
        found = list(dict.fromkeys(refs[grouping]))
    elif len(_measures(refs, profile["measures"])) > 1:
        return []
    else:
        found = list(dict.fromkeys(refs.get(grouping, [])))
    if len(found) > 1 or any(ref.kind != "Column" for ref in found):
        raise SpecError("a panel palette needs one category or series column; bind a single grouping field before assigning its ordered colours")
    return found


def _literal(value: object, ref: Ref) -> str:
    if value is None:
        return "null"
    if ref.type == "string" and isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    if ref.type == "boolean" and type(value) is bool:
        return "true" if value else "false"
    if ref.type == "int64" and type(value) is int:
        return f"{value}L"
    if ref.type in ("double", "decimal") and type(value) in (int, float, Decimal) and math.isfinite(value):
        return f"{value}{'M' if ref.type == 'decimal' else 'D'}"
    if ref.type == "dateTime":
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
            if isinstance(parsed, datetime):
                if parsed.tzinfo is not None:
                    parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
                return f"datetime'{parsed.isoformat(timespec='microseconds')}'"
            if isinstance(parsed, date):
                return f"datetime'{parsed.isoformat()}T00:00:00.000000'"
        except ValueError:
            pass
    raise SpecError(f"panel palette member {value!r} is incompatible with {key(ref)} ({ref.type}); refresh its actual typed member values")


def _selector(ref: Ref, value: str) -> dict:
    return {"data": [{"scopeId": {"Comparison": {"ComparisonKind": 0, "Left": ref.field(), "Right": {"Literal": {"Value": value}}}}}]}


def _colours(values: list[str]) -> list[str]:
    if not isinstance(values, list) or any(not isinstance(value, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", value) is None for value in values):
        raise SpecError("a panel palette is an ordered list of #RRGGBB colours")
    return [value.upper() for value in values]


def entries(colours: list[str], refs: dict[str, list[Ref]], members: dict[str, list] | None = None, profile: dict | None = None) -> list[dict]:
    profile = validate(profile)
    if profile["mode"] != "members":
        raise SpecError("member palette entries require a members capability declared in visual authoring YAML definitions")
    colours = _colours(colours)
    if not colours:
        return []
    found = [{"properties": {name: pbir.solid(colours[0]) for name in profile["defaults"]}}]
    if len(colours) == 1:
        return found
    grouped = requirements(refs, profile)
    measures = _measures(refs, profile["measures"])
    if grouped:
        ref = grouped[0]
        values = (members or {}).get(key(ref))
        if not isinstance(values, list):
            raise SpecError(
                f"panel palette needs actual members of {key(ref)}; resolve its category/series values from the bound model before building the report"
            )
        literals = list(dict.fromkeys(_literal(value, ref) for value in values))
        index = 0
        for value in literals:
            for measure in measures if len(measures) > 1 else [None]:
                selector = _selector(ref, value)
                if measure is not None:
                    selector["metadata"] = f"{measure.entity}.{measure.prop}"
                found.append({"properties": {profile["property"]: pbir.solid(colours[index % len(colours)])}, "selector": selector})
                index += 1
        return found
    if not measures:
        raise SpecError("panel palette has no category, series or measure binding; choose a visual with a supported colour field")
    for index, ref in enumerate(measures):
        found.append({"properties": {profile["property"]: pbir.solid(colours[index % len(colours)])}, "selector": {"metadata": f"{ref.entity}.{ref.prop}"}})
    return found


def objects(colours: list[str], refs: dict[str, list[Ref]], members: dict[str, list] | None, profile: dict) -> dict:
    profile = validate(profile)
    colours = _colours(colours)
    if not colours or profile["mode"] == "scoped":
        return {}
    if profile["mode"] == "properties":
        result = {}
        for index, target in enumerate(profile["targets"]):
            properties = pbir.properties(result, target["object"])
            properties[target["property"]] = pbir.solid(colours[index % len(colours)])
            properties.update(pbir.styled(target.get("flags", {})))
        return result
    return {profile["object"]: entries(colours, refs, members, profile)}
