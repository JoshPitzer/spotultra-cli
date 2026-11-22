from ... import config
from ...errors import SpecError
from . import headers, pbir, slots, text_metrics
from .layout import Box

MESSAGES_PATH = ("messages", "core", "report.yaml")


def _box(region):
    left, top, right, bottom = region
    return Box(left, top, right - left, bottom - top)


def _props(entries, name):
    result = {}
    for entry in entries.get(name, []):
        if entry.get("selector", {}).get("id", "default") == "default":
            result.update(entry.get("properties", {}))
    return result


def _style(properties):
    color = properties.get("fontColor")
    if not isinstance(color, dict) or "solid" not in color or not all(key in properties for key in ("fontFamily", "fontSize")):
        raise SpecError("composite figure text requires a font family, size and solid color")
    return {
        "fontFamily": properties["fontFamily"],
        "fontSize": f"{properties['fontSize']}pt",
        "color": properties["fontColor"]["solid"],
        "fontWeight": "bold" if properties.get("bold") else "normal",
        "fontStyle": "italic" if properties.get("italic") else "normal",
        "textDecoration": "underline" if properties.get("underline") else "none",
        "alignment": properties.get("horizontalAlignment", "left"),
    }


def _text(region, props, ref=None, text=None):
    item = {"kind": "text", "style": _style(props)}
    native = headers.child(item, ref=ref, text=text)
    return _box(region), native


def _surface(color, radius, border, shadow=None):
    background = {
        "shape": [{"properties": {"tileShape": "rectangleRoundedByPixel" if radius else "rectangle", "rectangleRoundedCurve": radius}}],
        "fill": [
            {"properties": {"show": True}},
            {"properties": {"fillColor": {"solid": color}, "transparency": 0}, "selector": {"id": "default"}},
        ],
        "outline": [
            {"properties": {"show": bool(border.get("show"))}},
            {"properties": {"weight": 1, **({"lineColor": border["color"]} if "color" in border else {})}, "selector": {"id": "default"}},
        ],
    }
    visual = headers.surface({"objects": background, "container": {}})
    visual["visualContainerObjects"] = headers.transparent_container()
    if shadow:
        visual["visualContainerObjects"]["dropShadow"] = pbir.styled(shadow)
    return visual


def _measure(fields, name, role):
    if not isinstance(name, str) or not name.strip():
        raise SpecError(f"figure {role} requires a report measure binding")
    ref = fields.ref(name)
    if ref.kind != "Measure":
        raise SpecError(f"figure {role} requires a measure")
    return ref


def _progress(fields, binding, component):
    if not isinstance(binding, dict) or set(binding) != {"value", "remaining"}:
        raise SpecError("figure progress requires value and remaining measure bindings")
    values = [_measure(fields, binding[key], "progress").projection() for key in ("value", "remaining")]
    objects = {name: [{"properties": {"show": False}}] for name in ("categoryAxis", "valueAxis", "legend", "labels")}
    objects["categoryAxis"][0]["properties"].update(innerPadding=0, outerPadding=0)
    objects["dataPoint"] = [
        {"properties": {"fill": {"solid": component[key]}}, "selector": {"metadata": ref["queryRef"]}}
        for key, ref in zip(("fill", "track"), values, strict=True)
    ]
    return {
        "visualType": "hundredPercentStackedBarChart",
        "query": {"queryState": {"Y": {"projections": values}}},
        "objects": pbir.styled(objects),
        "visualContainerObjects": headers.transparent_container(),
    }


def _text_room(region, outer, boxes, props):
    left, top, right, bottom = region
    available = slots.room(region, outer, [b for b in boxes if b != region], set(boxes))
    alignment = props.get("horizontalAlignment", "left")
    if alignment == "right":
        left = available[0]
    elif alignment == "left":
        right = available[2]
    else:
        stretch = min(left - available[0], available[2] - right)
        left, right = left - stretch, right + stretch
    height = min(available[3] - available[1], max(bottom - top, text_metrics.line_height(f"{props['fontSize']}pt")))
    y = min(max(available[1], (top + bottom - height) // 2), available[3] - height)
    return left, y, right, y + height


def visuals(box, style, item, fields, notes):
    if not isinstance(item, dict) or not isinstance(item.get("components"), dict):
        raise SpecError("a composite figure requires components mapping its child ids to report measures")
    main = {key: value for key, value in item.items() if key != "components"}
    if len(main) != 1:
        raise SpecError("a composite figure names one main measure and its component bindings")
    field, caption = next(iter(main.items()))
    if caption is not None and not isinstance(caption, str):
        raise SpecError("the primary figure caption must be text or null")
    primary, companion = fields.card(field)
    children = style["components"]
    dynamic = {child["id"] for child in children if child["role"] not in ("unsupported", "decoration")}
    if set(item["components"]) != dynamic:
        raise SpecError(config.data(*MESSAGES_PATH)["figure_render"]["dynamic"].format(field=field, children=config.listed(sorted(dynamic))))
    face = _props(style.get("container", {}), "background").get("color", {})
    if not isinstance(face, dict) or not isinstance(face.get("solid"), str):
        raise SpecError("a composite figure requires a reviewed solid surface color")
    border = _props(style["container"], "border")
    yield box, _surface(face["solid"], border.get("radius", 0), border, style["container"].get("dropShadow"))
    outer = box.x, box.y, box.right, box.bottom
    regions = [tuple(rect) for rect in (style["value_box"], style.get("label_box"), *(child["box"] for child in children)) if rect]
    for role, rect, measure, text in (
        ("value", style["value_box"], primary, None),
        ("label", style.get("label_box"), None, pbir.run(caption or companion or primary.prop, style.get("label_text", {}))["value"]),
    ):
        if rect:
            props = _props(style.get("objects", {}), role)
            yield _text(_text_room(tuple(rect), outer, regions, props), props, measure, text)
    for child in children:
        role, rect = child["role"], tuple(child["box"])
        if role == "unsupported":
            warning = f"figure component {child['id']!r} is unsupported: {child['reason']}"
            if warning not in notes:
                notes.append(warning)
        elif role == "decoration":
            yield _box(rect), _surface(child["fill"], 0, {})
        elif role == "progress":
            label = _props(style["objects"], "label") if style.get("label_box") else _props(style["objects"], "value")
            if rect[3] - rect[1] < text_metrics.line_height(f"{label['fontSize']}pt"):
                note = "Compact figure progress tracks are bound to measures; Power BI can suppress the bar at this height. Compare the rendered figure."
                if note not in notes:
                    notes.append(note)
            yield _box(rect), _progress(fields, item["components"][child["id"]], child)
        else:
            ref = _measure(fields, item["components"][child["id"]], role)
            if role == "status":
                region, visual = _text(rect, child["text"], ref=ref)
                container = visual["visualContainerObjects"]
                pbir.properties(container, "background").update(show=pbir.literal(True), color=pbir.solid(child["fill"]), transparency=pbir.literal(0))
                pbir.properties(container, "border").update(
                    show=pbir.literal(bool(child["radius"])), radius=pbir.literal(child["radius"]), width=pbir.literal(0)
                )
                yield region, visual
                continue
            props = child["text"]
            room = _text_room(rect, outer, regions, props)
            if role == "comparison_label":
                yield _text(room, props, text=ref.prop)
            else:
                yield _text(room, props, ref)
