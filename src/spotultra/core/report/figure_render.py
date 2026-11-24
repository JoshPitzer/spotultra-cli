from ... import config, datafiles
from ...errors import SpecError
from . import headers, pbir, slots, text_metrics
from .layout import Box


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_REPORT)["figure_render"]


def _roles() -> dict:
    return config.data(*datafiles.REPORT_FIGURES)["roles"]


def _points(size) -> str:
    return f"{size}{config.data(*datafiles.REPORT_PBIR)['sizes']['points']}"


def _box(region):
    left, top, right, bottom = region
    return Box(left, top, right - left, bottom - top)


def _props(entries, name):
    vocab = pbir.names()
    objects, default = vocab["objects"], vocab["selector_values"]["default"]
    result = {}
    for entry in entries.get(name, []):
        if entry.get(objects["selector"], {}).get(vocab["selector"]["id"], default) == default:
            result.update(entry.get(objects["properties"], {}))
    return result


def _style(properties):
    vocab = pbir.names()
    props, keys, written = vocab["properties"], vocab["text_style"], vocab["text_style_values"]
    color = properties.get(props["font_color"])
    if not isinstance(color, dict) or vocab["fill"]["solid"] not in color or not all(key in properties for key in (props["font_family"], props["font_size"])):
        raise SpecError(_texts()["font"])
    return {
        keys["font_family"]: properties[props["font_family"]],
        keys["font_size"]: _points(properties[props["font_size"]]),
        keys["color"]: properties[props["font_color"]][vocab["fill"]["solid"]],
        keys["font_weight"]: written["bold"] if properties.get(props["bold"]) else written["normal"],
        keys["font_style"]: written["italic"] if properties.get(props["italic"]) else written["normal"],
        keys["text_decoration"]: written["underline"] if properties.get(props["underline"]) else written["none"],
        "alignment": properties.get(props["horizontal_alignment"], vocab["alignment_values"]["left"]),
    }


def _text(region, props, ref=None, text=None):
    item = {"kind": config.data(*datafiles.REPORT_HEADERS)["item_kinds"]["text"], "style": _style(props)}
    native = headers.child(item, ref=ref, text=text)
    return _box(region), native


def _surface(color, radius, border, shadow=None):
    vocab = pbir.names()
    objects, props, shapes = vocab["objects"], vocab["properties"], vocab["tile_shape_values"]
    entry, selector, identity, default = objects["properties"], objects["selector"], vocab["selector"]["id"], vocab["selector_values"]["default"]
    background = {
        objects["shape"]: [{entry: {props["tile_shape"]: shapes["rounded"] if radius else shapes["rectangle"], props["rectangle_rounded_curve"]: radius}}],
        objects["fill"]: [
            {entry: {props["show"]: True}},
            {entry: {props["fill_color"]: {vocab["fill"]["solid"]: color}, props["transparency"]: 0}, selector: {identity: default}},
        ],
        objects["outline"]: [
            {entry: {props["show"]: bool(border.get(props["show"]))}},
            {
                entry: {props["weight"]: 1, **({props["line_color"]: border[props["color"]]} if props["color"] in border else {})},
                selector: {identity: default},
            },
        ],
    }
    visual = headers.surface({"objects": background, "container": {}})
    container = vocab["visual_config"]["container_objects"]
    visual[container] = headers.transparent_container()
    if shadow:
        visual[container][objects["drop_shadow"]] = pbir.styled(shadow)
    return visual


def _measure(fields, name, role):
    if not isinstance(name, str) or not name.strip():
        raise SpecError(_texts()["binding"].format(role=role))
    ref = fields.ref(name)
    if ref.kind != pbir.names()["query"]["measure"]:
        raise SpecError(_texts()["measure"].format(role=role))
    return ref


def _progress(fields, binding, component):
    spec = config.data(*datafiles.PROJECT_SPEC_KEYS)["report.yaml"]
    bound = (spec["progress_value"], spec["progress_remaining"])
    if not isinstance(binding, dict) or set(binding) != set(bound):
        raise SpecError(_texts()["progress"])
    vocab = pbir.names()
    names, props, visual, query = vocab["objects"], vocab["properties"], vocab["visual_config"], vocab["visual_query"]
    entry, axis = names["properties"], names["category_axis"]
    values = [_measure(fields, binding[key], _roles()["progress"]).projection() for key in bound]
    objects = {name: [{entry: {props["show"]: False}}] for name in (axis, names["value_axis"], names["legend"], names["labels"])}
    objects[axis][0][entry].update({props["inner_padding"]: 0, props["outer_padding"]: 0})
    objects[names["data_point"]] = [
        {
            entry: {props["fill"]: {vocab["fill"]["solid"]: component[key]}},
            names["selector"]: {vocab["selector"]["metadata"]: ref[vocab["projection"]["query_ref"]]},
        }
        for key, ref in zip(("fill", "track"), values, strict=True)
    ]
    return {
        visual["visual_type"]: vocab["visual_types"]["hundred_percent_stacked_bar"],
        visual["query"]: {query["query_state"]: {vocab["visual_roles"]["y"]: {query["projections"]: values}}},
        visual["objects"]: pbir.styled(objects),
        visual["container_objects"]: headers.transparent_container(),
    }


def _text_room(region, outer, boxes, props):
    vocab = pbir.names()
    sides, keys = vocab["alignment_values"], vocab["properties"]
    left, top, right, bottom = region
    available = slots.room(region, outer, [b for b in boxes if b != region], set(boxes))
    alignment = props.get(keys["horizontal_alignment"], sides["left"])
    if alignment == sides["right"]:
        left = available[0]
    elif alignment == sides["left"]:
        right = available[2]
    else:
        stretch = min(left - available[0], available[2] - right)
        left, right = left - stretch, right + stretch
    height = min(available[3] - available[1], max(bottom - top, text_metrics.line_height(_points(props[keys["font_size"]]))))
    y = min(max(available[1], (top + bottom - height) // 2), available[3] - height)
    return left, y, right, y + height


def visuals(box, style, item, fields, notes):
    texts, roles, vocab = _texts(), _roles(), pbir.names()
    objects, keys = vocab["objects"], vocab["properties"]
    components = config.data(*datafiles.PROJECT_SPEC_KEYS)["report.yaml"]["figure_components"]
    if not isinstance(item, dict) or not isinstance(item.get(components), dict):
        raise SpecError(texts["components"])
    main = {key: value for key, value in item.items() if key != components}
    if len(main) != 1:
        raise SpecError(texts["main"])
    field, caption = next(iter(main.items()))
    if caption is not None and not isinstance(caption, str):
        raise SpecError(texts["caption"])
    primary, companion = fields.card(field)
    children = style["components"]
    unbound = tuple(roles[name] for name in config.data(*datafiles.REPORT_FIGURES)["unbound_roles"])
    dynamic = {child["id"] for child in children if child["role"] not in unbound}
    if set(item[components]) != dynamic:
        raise SpecError(texts["dynamic"].format(field=field, children=config.listed(sorted(dynamic))))
    face = _props(style.get("container", {}), objects["background"]).get(keys["color"], {})
    if not isinstance(face, dict) or not isinstance(face.get(vocab["fill"]["solid"]), str):
        raise SpecError(texts["surface"])
    border = _props(style["container"], objects["border"])
    yield box, _surface(face[vocab["fill"]["solid"]], border.get(keys["radius"], 0), border, style["container"].get(objects["drop_shadow"]))
    outer = box.x, box.y, box.right, box.bottom
    regions = [tuple(rect) for rect in (style["value_box"], style.get("label_box"), *(child["box"] for child in children)) if rect]
    for role, rect, measure, text in (
        (objects["value"], style["value_box"], primary, None),
        (
            objects["label"],
            style.get("label_box"),
            None,
            pbir.run(caption or companion or primary.prop, style.get("label_text", {}))[vocab["text_run"]["value"]],
        ),
    ):
        if rect:
            props = _props(style.get("objects", {}), role)
            yield _text(_text_room(tuple(rect), outer, regions, props), props, measure, text)
    yield from _component_visuals(children, roles, texts, notes, objects, style, keys, fields, item, components, vocab, outer, regions)


def _component_visuals(children, roles, texts, notes, objects, style, keys, fields, item, components, vocab, outer, regions):
    for child in children:
        role, rect = child["role"], tuple(child["box"])
        if role == roles["unsupported"]:
            warning = texts["unsupported"].format(id=child["id"], reason=child["reason"])
            if warning not in notes:
                notes.append(warning)
        elif role == roles["decoration"]:
            yield _box(rect), _surface(child["fill"], 0, {})
        elif role == roles["progress"]:
            label = _props(style["objects"], objects["label"]) if style.get("label_box") else _props(style["objects"], objects["value"])
            if rect[3] - rect[1] < text_metrics.line_height(_points(label[keys["font_size"]])):
                note = texts["compact"]
                if note not in notes:
                    notes.append(note)
            yield _box(rect), _progress(fields, item[components][child["id"]], child)
        else:
            ref = _measure(fields, item[components][child["id"]], role)
            if role == roles["status"]:
                region, visual = _text(rect, child["text"], ref=ref)
                container = visual[vocab["visual_config"]["container_objects"]]
                pbir.properties(container, objects["background"]).update(
                    {keys["show"]: pbir.literal(True), keys["color"]: pbir.solid(child["fill"]), keys["transparency"]: pbir.literal(0)}
                )
                pbir.properties(container, objects["border"]).update(
                    {keys["show"]: pbir.literal(bool(child["radius"])), keys["radius"]: pbir.literal(child["radius"]), keys["width"]: pbir.literal(0)}
                )
                yield region, visual
                continue
            props = child["text"]
            room = _text_room(rect, outer, regions, props)
            if role == roles["comparison_label"]:
                yield _text(room, props, text=ref.prop)
            else:
                yield _text(room, props, ref)
