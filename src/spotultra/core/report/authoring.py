import math
import re
from copy import deepcopy
from datetime import datetime

from ... import config
from ...errors import SpecError
from . import pbir

MESSAGES_PATH = ("messages", "core", "report.yaml")
_BINDING_KEYS = {"expr", "Expression", "Column", "Measure", "SourceRef", "SelectRef", "Aggregation", "Hierarchy", "HierarchyLevel", "query", "queryState"}


def native_capabilities(definition: dict, scope: str = "objects") -> dict:
    slots = definition.get("slots") if isinstance(definition, dict) else None
    if not isinstance(slots, dict):
        raise SpecError("native formatting requires the selected visual's YAML authoring slots")
    result = {}
    for slot in slots.values():
        target = slot.get("target") if isinstance(slot, dict) else None
        prefix, separator, group = target.partition(".") if isinstance(target, str) else (None, None, None)
        if prefix != scope or not separator or not group or "." in group:
            continue
        properties = slot.get("properties")
        if not isinstance(properties, dict):
            raise SpecError("native formatting YAML slots must declare properties")
        supported = slot.get("native_properties", list(properties))
        aliases = slot.get("aliases", {})
        sources = slot.get("native_sources", [])
        if (
            not isinstance(supported, list)
            or any(not isinstance(name, str) or not name for name in supported)
            or not isinstance(aliases, dict)
            or not isinstance(sources, list)
            or any(not isinstance(name, str) or not name for name in sources)
        ):
            raise SpecError("native formatting YAML slots must declare property names and alias mappings")
        held = result.setdefault(group, {"properties": [], "aliases": {}, "sources": []})
        if any(name in held["aliases"] and held["aliases"][name] != rule for name, rule in aliases.items()):
            raise SpecError("native formatting YAML slots cannot declare conflicting aliases for the same target")
        held["properties"] = sorted(set(held["properties"]) | set(supported))
        held["aliases"].update(deepcopy(aliases))
        held["sources"] = list(dict.fromkeys([*(name for name in [*held["sources"], *sources] if name != group), group]))
    return result


def _native_alias(value, rule: dict):
    values = rule.get("values")
    if values is None:
        return deepcopy(value)
    if not isinstance(values, dict) or any(not isinstance(name, str) for name in values):
        raise SpecError("native formatting YAML aliases must declare text value mappings")
    literal = value.get("expr", {}).get("Literal", {}).get("Value") if isinstance(value, dict) else None
    candidate = literal[1:-1].replace("''", "'") if isinstance(literal, str) and literal.startswith("'") and literal.endswith("'") else value
    if not isinstance(candidate, str) or candidate not in values:
        raise SpecError("native formatting value is not supported by its declared YAML alias")
    mapped = deepcopy(values[candidate])
    return pbir.literal(mapped) if literal is not None else mapped


def native_objects(definition: dict | None, objects: dict, scope: str = "objects") -> dict:
    if not isinstance(objects, dict):
        raise SpecError("native formatting objects must be a mapping")
    if definition is None:
        return deepcopy(objects)
    capabilities = native_capabilities(definition, scope)
    result = {}
    for group, capability in capabilities.items():
        supported = set(capability["properties"])
        for source_group in capability["sources"]:
            entries = objects.get(source_group, [])
            if not isinstance(entries, list):
                raise SpecError("native formatting groups must contain property entries")
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("properties"), dict):
                    raise SpecError("native formatting entries must contain properties")
                properties = {name: deepcopy(value) for name, value in entry["properties"].items() if name in supported}
                for source, rule in capability["aliases"].items():
                    if not isinstance(source, str) or not isinstance(rule, dict) or set(rule) - {"property", "properties", "values"}:
                        raise SpecError("native formatting YAML aliases name properties and optional value mappings")
                    targets = rule.get("properties", [rule.get("property")])
                    if (
                        ("property" in rule) == ("properties" in rule)
                        or not isinstance(targets, list)
                        or not targets
                        or any(not isinstance(target, str) or target not in supported for target in targets)
                    ):
                        raise SpecError("native formatting YAML aliases must target declared native properties")
                    if source in entry["properties"]:
                        for target in targets:
                            if target not in properties:
                                properties[target] = _native_alias(entry["properties"][source], rule)
                if properties:
                    pbir.merge_entries(result, group, [{**deepcopy(entry), "properties": properties}])
    return result


def _finite(value) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _literal(value, where: str):
    if value is None or type(value) in (str, bool):
        return value
    if _finite(value):
        return value
    if isinstance(value, list):
        return [_literal(item, where) for item in value]
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise SpecError(f"appearance {where}: structured values must have text keys")
        if any(key in _BINDING_KEYS and isinstance(item, (dict, list)) for key, item in value.items()):
            raise SpecError(f"appearance {where}: model bindings and expressions belong to the prebound catalog, not appearance values")
        return {key: _literal(item, where) for key, item in value.items()}
    raise SpecError(f"appearance {where}: use finite JSON literal values")


def _number(value, where: str, integer: bool = False):
    if not _finite(value) or (integer and type(value) is not int):
        raise SpecError(f"appearance {where}: use a finite {'integer' if integer else 'number'}")
    return value


def _text(value, where: str, nonempty: bool = False):
    if not isinstance(value, str) or (nonempty and not value.strip()):
        raise SpecError(f"appearance {where}: use {'nonempty ' if nonempty else ''}text")
    return value


def _members(descriptor: dict, where: str) -> list:
    members = descriptor.get("allMembers") if isinstance(descriptor, dict) else None
    if not isinstance(members, list) or not members or any(not isinstance(member, dict) or "value" not in member for member in members):
        raise SpecError(f"appearance {where}: the YAML control must declare enumeration members")
    return [member["value"] for member in members]


def _enumeration(value, descriptor: dict, where: str):
    if not any(type(value) is type(member) and value == member for member in _members(descriptor, where)):
        raise SpecError(f"appearance {where}: choose one of the control's declared YAML enumeration values")
    return value


def _fill(value, descriptor: dict, where: str):
    solid = descriptor.get("solid") if isinstance(descriptor, dict) else None
    if not isinstance(solid, dict) or "color" not in solid:
        raise SpecError(f"appearance {where}: the YAML fill control must declare its solid colour type")
    color = solid["color"]
    nullable = isinstance(color, dict) and color.get("nullable") is True
    if isinstance(value, dict) and set(value) == {"solid"}:
        value = value["solid"]
        if isinstance(value, dict) and set(value) == {"color"}:
            value = value["color"]
    if value is None and nullable:
        return {"solid": None}
    if not isinstance(value, str) or re.fullmatch(r"#[0-9A-Fa-f]{6}", value) is None:
        raise SpecError(f"appearance {where}: use a #RRGGBB colour" + (" or null" if nullable else ""))
    return {"solid": value}


def _typed(value, descriptor: dict, where: str):
    if not isinstance(descriptor, dict) or not descriptor:
        raise SpecError(f"appearance {where}: the YAML control must declare its type")
    if "variant" in descriptor:
        variants = descriptor["variant"]
        if not isinstance(variants, list) or not variants:
            raise SpecError(f"appearance {where}: the YAML control must declare variant types")
        if descriptor.get("variantDeleteEmpty") and value == "":
            return None
        for variant in variants:
            try:
                return _typed(value, variant, where)
            except SpecError:
                pass
        raise SpecError(f"appearance {where}: the value does not match a declared YAML variant type")
    if "bool" in descriptor:
        if type(value) is not bool:
            raise SpecError(f"appearance {where}: use true or false")
        return value
    if "numeric" in descriptor or "integer" in descriptor:
        return _number(value, where, "integer" in descriptor)
    if "text" in descriptor:
        return _text(value, where)
    if "none" in descriptor:
        if value is not None:
            raise SpecError(f"appearance {where}: this control accepts null")
        return None
    if "enumeration" in descriptor:
        return _enumeration(value, descriptor["enumeration"], where)
    if "flagsEnumeration" in descriptor:
        value = _number(value, where, True)
        mask = 0
        for member in _members(descriptor["flagsEnumeration"], where):
            if type(member) is not int or member < 0:
                raise SpecError(f"appearance {where}: YAML flag members must be nonnegative integers")
            mask |= member
        if value < 0 or value & ~mask:
            raise SpecError(f"appearance {where}: use only the control's declared YAML flag values")
        return value
    if "enumerationList" in descriptor:
        if not isinstance(value, list):
            raise SpecError(f"appearance {where}: use a list of declared YAML enumeration values")
        declared = descriptor["enumerationList"]
        if not isinstance(declared, dict):
            raise SpecError(f"appearance {where}: the YAML list control must declare its enumeration members")
        members = declared.get("members", {})
        return [_enumeration(item, members, where) for item in value]
    if "fill" in descriptor:
        return _fill(value, descriptor["fill"], where)
    if "formatting" in descriptor:
        formatting = descriptor["formatting"]
        if not isinstance(formatting, dict) or len(formatting) != 1:
            raise SpecError(f"appearance {where}: the YAML control must declare one formatting type")
        kind = next(iter(formatting))
        if kind in ("fontSize", "labelDisplayUnits", "displayUnitsWithoutAuto"):
            value = _number(value, where)
            if kind == "fontSize" and value <= 0:
                raise SpecError(f"appearance {where}: font size must be above zero")
            return value
        return _text(value, where, kind == "fontFamily")
    if "dateTime" in descriptor:
        text = _text(value, where)
        try:
            return {"dateTime": datetime.fromisoformat(text.replace("Z", "+00:00")).isoformat()}
        except ValueError:
            raise SpecError(f"appearance {where}: use an ISO date or date-time literal") from None
    if "misc" in descriptor or "reference" in descriptor:
        return _text(value, where)
    if "image" in descriptor:
        if not isinstance(value, dict):
            raise SpecError(f"appearance {where}: use an image object")
        declared = descriptor["image"]
        properties = declared.get("subProperties") if isinstance(declared, dict) else None
        if not isinstance(properties, dict) or any(not isinstance(item, dict) for item in properties.values()):
            raise SpecError(f"appearance {where}: the YAML image control must declare its properties")
        required = {name for name, item in properties.items() if item.get("required")}
        if set(value) - set(properties) or required - set(value):
            raise SpecError(f"appearance {where}: image properties must match the control's YAML definition")
    return deepcopy(value)


def _staging(slot: dict, controls: dict, context: dict | None, name: str) -> None:
    if context is None or "staging" not in slot:
        return
    rule = slot["staging"]
    if not isinstance(rule, dict) or set(rule) != {"when", "requires", "message"}:
        raise SpecError(config.data(*MESSAGES_PATH)["authoring"]["staging"].format(name=name))
    when, requires = rule["when"], rule["requires"]
    if not isinstance(when, dict) or set(when) != {"control", "equals"} or not isinstance(when["control"], str):
        raise SpecError(f"appearance {name}: YAML staging conditions name a control and its comparison value")
    actual = controls.get(when["control"])
    if when["control"] not in controls or type(actual) is not type(when["equals"]) or actual != when["equals"]:
        return
    if not isinstance(requires, dict) or set(requires) != {"path", "type"} or not isinstance(requires["path"], str) or not requires["path"]:
        raise SpecError(f"appearance {name}: YAML staging requirements name a context path and type")
    value = context
    for key in requires["path"].split("."):
        value = value.get(key) if isinstance(value, dict) else None
    checks = {
        "object": isinstance(value, dict) and bool(value),
        "array": isinstance(value, list) and bool(value),
        "string": isinstance(value, str) and bool(value),
        "number": _finite(value),
        "integer": type(value) is int,
        "boolean": type(value) is bool,
        "null": value is None,
    }
    if not isinstance(requires["type"], str) or requires["type"] not in checks or not isinstance(rule["message"], str):
        raise SpecError(f"appearance {name}: YAML staging requirements need a supported JSON type and text message")
    if not checks[requires["type"]]:
        raise SpecError(f"appearance {name}: {rule['message']}")


def materialize(definition: dict, values: object, context: dict | None = None) -> dict:
    result = {"objects": {}, "container": {}}
    if values is None:
        return result
    if not isinstance(values, dict):
        raise SpecError("appearance must map named YAML authoring slots to their control values")
    slots = definition.get("slots") if isinstance(definition, dict) else None
    if values and not isinstance(slots, dict):
        raise SpecError("appearance requires the selected visual's YAML authoring slots")
    for name, controls in values.items():
        slot = slots.get(name) if isinstance(name, str) else None
        if not isinstance(slot, dict):
            raise SpecError(f"appearance: unknown YAML authoring slot {name!r}")
        target = slot.get("target")
        if target == "position":
            raise SpecError(f"appearance {name}: edit the panel's measured box with `example layers --elements` before recording its design")
        prefix, separator, group = target.partition(".") if isinstance(target, str) else (None, None, None)
        part = {"objects": "objects", "visualContainerObjects": "container"}.get(prefix)
        if not separator or not group or "." in group or part is None:
            raise SpecError(f"appearance {name}: YAML slot target must name one native objects or container group")
        properties = slot.get("properties")
        if not isinstance(properties, dict) or not isinstance(controls, dict):
            raise SpecError(f"appearance {name}: map named YAML controls to their values")
        _staging(slot, controls, context, name)
        for control, value in controls.items():
            declared = properties.get(control) if isinstance(control, str) else None
            if not isinstance(declared, dict):
                raise SpecError(f"appearance {name}: unknown YAML control {control!r}")
            where = f"{name}.{control}"
            value = _typed(_literal(value, where), declared.get("type"), where)
            pbir.properties(result[part], group)[control] = value
    return result
