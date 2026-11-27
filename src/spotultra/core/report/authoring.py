import math
import re
from copy import deepcopy

from ... import config, datafiles
from ...errors import SpecError
from . import pbir


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_REPORT)["authoring"]


def _binding_keys() -> set:
    names = pbir.names()
    query = names["query"]
    return {
        *(query[name] for name in ("expr", "expression", "column", "measure", "source_ref", "select_ref", "aggregation", "hierarchy", "hierarchy_level")),
        names["visual_config"]["query"],
        names["visual_query"]["query_state"],
    }


def native_capabilities(definition: dict, scope: str | None = None) -> dict:
    texts, dot = _texts(), config.data(*datafiles.REPORT_AUTHORING)["target"]["separator"]
    scope = pbir.names()["visual_config"]["objects"] if scope is None else scope
    slots = definition.get("slots") if isinstance(definition, dict) else None
    if not isinstance(slots, dict):
        raise SpecError(texts["slots_required"])
    result = {}
    for slot in slots.values():
        target = slot.get("target") if isinstance(slot, dict) else None
        prefix, separator, group = target.partition(dot) if isinstance(target, str) else (None, None, None)
        if prefix != scope or not separator or not group or dot in group:
            continue
        properties = slot.get("properties")
        if not isinstance(properties, dict):
            raise SpecError(texts["properties"])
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
            raise SpecError(texts["names"])
        held = result.setdefault(group, {"properties": [], "aliases": {}, "sources": []})
        if any(name in held["aliases"] and held["aliases"][name] != rule for name, rule in aliases.items()):
            raise SpecError(texts["conflicting"])
        held["properties"] = sorted(set(held["properties"]) | set(supported))
        held["aliases"].update(deepcopy(aliases))
        held["sources"] = list(dict.fromkeys([*(name for name in [*held["sources"], *sources] if name != group), group]))
    return result


def _native_alias(value, rule: dict):
    values = rule.get("values")
    if values is None:
        return deepcopy(value)
    if not isinstance(values, dict) or any(not isinstance(name, str) for name in values):
        raise SpecError(_texts()["alias_values"])
    names = pbir.names()
    query, literals = names["query"], names["literals"]
    quote = literals["quote"]
    literal = value.get(query["expr"], {}).get(query["literal"], {}).get(query["value"]) if isinstance(value, dict) else None
    candidate = (
        literal[len(quote) : -len(quote)].replace(literals["quote_escaped"], quote)
        if isinstance(literal, str) and literal.startswith(quote) and literal.endswith(quote)
        else value
    )
    if not isinstance(candidate, str) or candidate not in values:
        raise SpecError(_texts()["alias_value"])
    mapped = deepcopy(values[candidate])
    return pbir.literal(mapped) if literal is not None else mapped


def native_objects(definition: dict | None, objects: dict, scope: str | None = None) -> dict:
    texts, entry_key = _texts(), pbir.names()["objects"]["properties"]
    if not isinstance(objects, dict):
        raise SpecError(texts["objects"])
    if definition is None:
        return deepcopy(objects)
    capabilities = native_capabilities(definition, scope)
    result = {}
    for group, capability in capabilities.items():
        supported = set(capability["properties"])
        for source_group in capability["sources"]:
            entries = objects.get(source_group, [])
            if not isinstance(entries, list):
                raise SpecError(texts["groups"])
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get(entry_key), dict):
                    raise SpecError(texts["entries"])
                properties = {name: deepcopy(value) for name, value in entry[entry_key].items() if name in supported}
                for source, rule in capability["aliases"].items():
                    if not isinstance(source, str) or not isinstance(rule, dict) or set(rule) - {"property", "properties", "values"}:
                        raise SpecError(texts["aliases"])
                    targets = rule.get("properties", [rule.get("property")])
                    if (
                        ("property" in rule) == ("properties" in rule)
                        or not isinstance(targets, list)
                        or not targets
                        or any(not isinstance(target, str) or target not in supported for target in targets)
                    ):
                        raise SpecError(texts["alias_targets"])
                    if source in entry[entry_key]:
                        for target in targets:
                            if target not in properties:
                                properties[target] = _native_alias(entry[entry_key][source], rule)
                if properties:
                    pbir.merge_entries(result, group, [{**deepcopy(entry), entry_key: properties}])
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
            raise SpecError(_texts()["text_keys"].format(where=where))
        bindings = _binding_keys()
        if any(key in bindings and isinstance(item, (dict, list)) for key, item in value.items()):
            raise SpecError(_texts()["bindings"].format(where=where))
        return {key: _literal(item, where) for key, item in value.items()}
    raise SpecError(_texts()["literal"].format(where=where))


def _number(value, where: str, integer: bool = False):
    if not _finite(value) or (integer and type(value) is not int):
        raise SpecError(_texts()["integer" if integer else "number"].format(where=where))
    return value


def _text(value, where: str, nonempty: bool = False):
    if not isinstance(value, str) or (nonempty and not value.strip()):
        raise SpecError(_texts()["nonempty_text" if nonempty else "text"].format(where=where))
    return value


def _members(descriptor: dict, where: str) -> list:
    keys = config.data(*datafiles.REPORT_AUTHORING)["descriptor_keys"]
    members = descriptor.get(keys["all_members"]) if isinstance(descriptor, dict) else None
    if not isinstance(members, list) or not members or any(not isinstance(member, dict) or keys["value"] not in member for member in members):
        raise SpecError(_texts()["members"].format(where=where))
    return [member[keys["value"]] for member in members]


def _enumeration(value, descriptor: dict, where: str):
    if not any(type(value) is type(member) and value == member for member in _members(descriptor, where)):
        raise SpecError(_texts()["enumeration"].format(where=where))
    return value


def _fill(value, descriptor: dict, where: str):
    keys = config.data(*datafiles.REPORT_AUTHORING)["descriptor_keys"]
    solid = descriptor.get(keys["solid"]) if isinstance(descriptor, dict) else None
    if not isinstance(solid, dict) or keys["color"] not in solid:
        raise SpecError(_texts()["fill"].format(where=where))
    color = solid[keys["color"]]
    nullable = isinstance(color, dict) and color.get(keys["nullable"]) is True
    shorthand, colour = pbir.names()["fill"]["solid"], pbir.names()["fill"]["color"]
    if isinstance(value, dict) and set(value) == {shorthand}:
        value = value[shorthand]
        if isinstance(value, dict) and set(value) == {colour}:
            value = value[colour]
    if value is None and nullable:
        return {shorthand: None}
    if not isinstance(value, str) or re.fullmatch(config.data(*datafiles.REPORT_PATTERNS)["hex_colour"], value) is None:
        raise SpecError(_texts()["colour_or_null" if nullable else "colour"].format(where=where))
    return {shorthand: value}


def _typed(value, descriptor: dict, where: str):
    texts, values = _texts(), config.data(*datafiles.REPORT_AUTHORING)
    keys, formats = values["descriptor_keys"], values["formatting_kinds"]
    if not isinstance(descriptor, dict) or not descriptor:
        raise SpecError(texts["type"].format(where=where))
    if keys["variant"] in descriptor:
        return _typed_variant(value, descriptor, where, texts, keys)
    if keys["bool"] in descriptor:
        if type(value) is not bool:
            raise SpecError(texts["bool"].format(where=where))
        return value
    if keys["numeric"] in descriptor or keys["integer"] in descriptor:
        return _number(value, where, keys["integer"] in descriptor)
    if keys["text"] in descriptor:
        return _text(value, where)
    if keys["none"] in descriptor:
        if value is not None:
            raise SpecError(texts["none"].format(where=where))
        return None
    if keys["enumeration"] in descriptor:
        return _enumeration(value, descriptor[keys["enumeration"]], where)
    if keys["flags_enumeration"] in descriptor:
        return _typed_flags(value, descriptor, where, texts, keys)
    if keys["enumeration_list"] in descriptor:
        if not isinstance(value, list):
            raise SpecError(texts["enumeration_list"].format(where=where))
        declared = descriptor[keys["enumeration_list"]]
        if not isinstance(declared, dict):
            raise SpecError(texts["list_members"].format(where=where))
        members = declared.get(keys["members"], {})
        return [_enumeration(item, members, where) for item in value]
    return _typed_rest(value, descriptor, where, texts, values, keys, formats)


def _typed_variant(value, descriptor: dict, where: str, texts: dict, keys: dict):
    variants = descriptor[keys["variant"]]
    if not isinstance(variants, list) or not variants:
        raise SpecError(texts["variants"].format(where=where))
    if descriptor.get(keys["variant_delete_empty"]) and value == "":
        return None
    for variant in variants:
        try:
            return _typed(value, variant, where)
        except SpecError:
            pass
    raise SpecError(texts["variant"].format(where=where))


def _typed_flags(value, descriptor: dict, where: str, texts: dict, keys: dict):
    value = _number(value, where, True)
    mask = 0
    for member in _members(descriptor[keys["flags_enumeration"]], where):
        if type(member) is not int or member < 0:
            raise SpecError(texts["flag_members"].format(where=where))
        mask |= member
    if value < 0 or value & ~mask:
        raise SpecError(texts["flags"].format(where=where))
    return value


def _typed_rest(value, descriptor: dict, where: str, texts: dict, values: dict, keys: dict, formats: dict):
    if keys["fill"] in descriptor:
        return _fill(value, descriptor[keys["fill"]], where)
    if keys["formatting"] in descriptor:
        formatting = descriptor[keys["formatting"]]
        if not isinstance(formatting, dict) or len(formatting) != 1:
            raise SpecError(texts["formatting"].format(where=where))
        kind = next(iter(formatting))
        if kind in {formats[name] for name in values["numeric_formatting"]}:
            value = _number(value, where)
            if kind == formats["font_size"] and value <= 0:
                raise SpecError(texts["font_size"].format(where=where))
            return value
        return _text(value, where, kind == formats["font_family"])
    if keys["date_time"] in descriptor:
        text = _text(value, where)
        try:
            return {config.data(*datafiles.REPORT_PBIR)["styled"]["date_time"]: config.parse(text).isoformat()}
        except ValueError:
            raise SpecError(texts["datetime"].format(where=where)) from None
    if keys["misc"] in descriptor or keys["reference"] in descriptor:
        return _text(value, where)
    if keys["image"] in descriptor:
        if not isinstance(value, dict):
            raise SpecError(texts["image"].format(where=where))
        declared = descriptor[keys["image"]]
        properties = declared.get(keys["sub_properties"]) if isinstance(declared, dict) else None
        if not isinstance(properties, dict) or any(not isinstance(item, dict) for item in properties.values()):
            raise SpecError(texts["image_properties"].format(where=where))
        required = {name for name, item in properties.items() if item.get(keys["required"])}
        if set(value) - set(properties) or required - set(value):
            raise SpecError(texts["image_match"].format(where=where))
    return deepcopy(value)


def _staging(slot: dict, controls: dict, context: dict | None, name: str) -> None:
    texts, values = _texts(), config.data(*datafiles.REPORT_AUTHORING)
    staging = values["staging"]
    if context is None or staging["slot_key"] not in slot:
        return
    rule_keys, condition, requirement = staging["rule_keys"], staging["condition_keys"], staging["requirement_keys"]
    rule = slot[staging["slot_key"]]
    if not isinstance(rule, dict) or set(rule) != set(rule_keys.values()):
        raise SpecError(texts["staging"].format(name=name))
    when, requires = rule[rule_keys["when"]], rule[rule_keys["requires"]]
    control, equals = condition["control"], condition["equals"]
    if not isinstance(when, dict) or set(when) != {control, equals} or not isinstance(when[control], str):
        raise SpecError(texts["staging_condition"].format(name=name))
    actual = controls.get(when[control])
    if when[control] not in controls or type(actual) is not type(when[equals]) or actual != when[equals]:
        return
    path, kind = requirement["path"], requirement["type"]
    if not isinstance(requires, dict) or set(requires) != {path, kind} or not isinstance(requires[path], str) or not requires[path]:
        raise SpecError(texts["staging_requirement"].format(name=name))
    value = context
    for key in requires["path"].split(values["staging"]["path_separator"]):
        value = value.get(key) if isinstance(value, dict) else None
    types = values["json_types"]
    checks = {
        types["object"]: isinstance(value, dict) and bool(value),
        types["array"]: isinstance(value, list) and bool(value),
        types["string"]: isinstance(value, str) and bool(value),
        types["number"]: _finite(value),
        types["integer"]: type(value) is int,
        types["boolean"]: type(value) is bool,
        types["null"]: value is None,
    }
    if not isinstance(requires["type"], str) or requires["type"] not in checks or not isinstance(rule["message"], str):
        raise SpecError(texts["staging_type"].format(name=name))
    if not checks[requires["type"]]:
        raise SpecError(texts["staging_failed"].format(name=name, message=rule["message"]))


def materialize(definition: dict, values: object, context: dict | None = None) -> dict:
    result = {"objects": {}, "container": {}}
    if values is None:
        return result
    texts, names = _texts(), pbir.names()
    dot, member = config.data(*datafiles.REPORT_AUTHORING)["target"]["separator"], config.data(*datafiles.REPORT_PBIR)["styled"]["member"]
    parts = {names["visual_config"]["objects"]: "objects", names["visual_config"]["container_objects"]: "container"}
    if not isinstance(values, dict):
        raise SpecError(texts["values"])
    slots = definition.get("slots") if isinstance(definition, dict) else None
    if values and not isinstance(slots, dict):
        raise SpecError(texts["slots"])
    for name, controls in values.items():
        slot = slots.get(name) if isinstance(name, str) else None
        if not isinstance(slot, dict):
            raise SpecError(texts["unknown_slot"].format(name=name))
        target = slot.get("target")
        if target == names["visual"]["position"]:
            raise SpecError(texts["position"].format(name=name))
        prefix, separator, group = target.partition(dot) if isinstance(target, str) else (None, None, None)
        part = parts.get(prefix)
        if not separator or not group or dot in group or part is None:
            raise SpecError(texts["target"].format(name=name))
        properties = slot.get("properties")
        if not isinstance(properties, dict) or not isinstance(controls, dict):
            raise SpecError(texts["controls"].format(name=name))
        _staging(slot, controls, context, name)
        for control, value in controls.items():
            declared = properties.get(control) if isinstance(control, str) else None
            if not isinstance(declared, dict):
                raise SpecError(texts["unknown_control"].format(name=name, control=control))
            where = member.format(where=name, key=control)
            value = _typed(_literal(value, where), declared.get("type"), where)
            pbir.properties(result[part], group)[control] = value
    return result
