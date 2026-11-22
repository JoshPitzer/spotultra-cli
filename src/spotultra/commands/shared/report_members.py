from ...core import dax
from ...core.model.semantic import Model
from ...core.report import palette, slots
from ...core.report.fields import Fields, Ref, field_list
from ...errors import ServiceError
from ...exchange import instructions, layout


def required(spec: dict, model: Model, template: dict) -> list[Ref]:
    held = slots.of(slots.read(template.get("layout", {}).get("slots")), "visual")
    registry = template.get("visuals") or {}
    fields, found = Fields(model), []
    for page in spec.get("pages") or []:
        if not isinstance(page, dict):
            continue
        for item, slot in zip(page.get("visuals") or [], held, strict=False):
            colours = slot.visual.get("palette")
            if not isinstance(colours, list) or len(colours) < 2 or not isinstance(item, dict):
                continue
            kinds = [name for name in item if name in registry]
            if len(kinds) != 1:
                continue
            refs: dict[str, list[Ref]] = {}
            for name, role in registry[kinds[0]]["roles"].items():
                if name in item:
                    refs.setdefault(role, []).extend(fields.labelled(value)[0] for value in field_list(item[name]))
            native = registry[kinds[0]].get("visual")
            profile = ((template.get("visual_authoring") or {}).get(native) or {}).get("palette")
            found.extend(palette.requirements(refs, profile))
    return list(dict.fromkeys(found))


def queries(spec: dict, model: Model, template: dict) -> list[tuple[str, str]]:
    found = []
    for ref in required(spec, model, template):
        column = dax.column(ref.entity, ref.prop)
        alias = layout.names()["dax"]["palette_alias"]
        query = layout.names()["dax"]["palette_values"].format(column=column, alias=alias)
        found.append((palette.key(ref), query))
    return found


def values(answered: dict[str, list]) -> dict[str, list]:
    found = {}
    for key, rows in answered.items():
        alias = layout.names()["dax"]["palette_alias"]
        if not isinstance(rows, list) or any(not isinstance(row, dict) or alias not in row for row in rows):
            raise ServiceError(instructions.text("palette_rows", key=key))
        found[key] = [row[alias] for row in rows]
    return found
