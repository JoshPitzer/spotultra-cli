import hashlib
import json
import re
from copy import deepcopy

from ..core.design import elements
from ..core.report import slots, theme
from ..errors import ProjectError

GROUP_KEYS = {"box", "surface", "items"}
SURFACE_KEYS = {"background", "border", "radius"}
TEXT_KEYS = {"id", "kind", "box", "alignment", "typography", "content"}
IMAGE_KEYS = {"id", "kind", "box", "logo"}
IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")


def _elements(entry: dict) -> list[dict]:
    found = {}
    for region in entry.get("elements", []):
        for item in region["items"]:
            found.setdefault(tuple(item["box"]), item)
    return [found[box] for box in slots.reading_order(list(found))]


def _box(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None


def _contains(outer: tuple, inner: tuple) -> bool:
    return outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def remaining(entry: dict) -> list[dict]:
    names = entry.get("names", {})
    named = {_box(names.get(key)) for key in ("title", "subtitle")} if isinstance(names, dict) else set()
    return [item for item in _elements(entry) if tuple(item["box"]) not in named]


def _sample(value: object, parent: tuple, name: str) -> list | None:
    if value is None:
        return None
    box = _box(value)
    if box is None or not _contains(parent, box):
        raise ProjectError(f"--design: header {name} box must lie within its measured group: {value} is not inside {list(parent)}")
    return list(box)


def _surface(value: object, parent: tuple) -> dict:
    if not isinstance(value, dict) or set(value) != SURFACE_KEYS:
        raise ProjectError("--design: header surface states background and border sample boxes or null, and radius")
    radius = value["radius"]
    if type(radius) is not int or not 0 <= radius <= min(parent[2] - parent[0], parent[3] - parent[1]) // 2:
        raise ProjectError("--design: header radius must be a whole number fitting within its group")
    return {"radius": radius, **{key: _sample(value[key], parent, key) for key in ("background", "border")}}


def _content(value: object) -> dict:
    if not isinstance(value, dict):
        raise ProjectError("--design: header content states literal text or dynamic intent, binding and preview")
    if set(value) == {"text"}:
        if not isinstance(value["text"], str) or not value["text"].strip():
            raise ProjectError("--design: literal header text must be nonempty")
    elif set(value) == {"intent", "binding", "preview"}:
        if any(not isinstance(value[key], str) or not value[key].strip() for key in ("intent", "preview")):
            raise ProjectError("--design: dynamic header content requires descriptive intent and explicit sample preview text")
        if value["binding"] is not None and (not isinstance(value["binding"], str) or not value["binding"].strip()):
            raise ProjectError("--design: header binding is a measure name or null when unresolved")
    else:
        raise ProjectError("--design: header content states exactly text, or intent, binding and preview")
    return dict(value)


def _item(value: object, parent: tuple, used: set[str]) -> dict:
    if not isinstance(value, dict) or value.get("kind") not in ("text", "image"):
        raise ProjectError("--design: a header child kind is text or image")
    keys = TEXT_KEYS if value["kind"] == "text" else IMAGE_KEYS
    if set(value) != keys:
        raise ProjectError(f"--design: a header {value['kind']} child states exactly {', '.join(sorted(keys))}")
    identity = value["id"]
    if not isinstance(identity, str) or not IDENTIFIER.fullmatch(identity) or identity.casefold() in used:
        raise ProjectError("--design: header child ids must be unique identifiers starting with a letter")
    used.add(identity.casefold())
    box = _sample(value["box"], parent, "child")
    if box is None:
        raise ProjectError("--design: a header child needs a measured box")
    found = {"id": identity, "kind": value["kind"], "box": box}
    if value["kind"] == "image":
        if type(value["logo"]) is not bool:
            raise ProjectError("--design: a header image child states logo true for a company or product logo, or false for other artwork")
        return {**found, "logo": value["logo"]}
    if value["alignment"] not in ("left", "center", "right"):
        raise ProjectError("--design: header text alignment is left, center or right")
    style = value["typography"]
    problems = theme.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError("--design: header child typography: " + "; ".join(problems))
    if "color" in style:
        raise ProjectError("--design: header text colour is measured from its source box")
    if style["fontWeight"] not in ("normal", "bold") or style.get("textDecoration", "none") not in ("none", "underline"):
        raise ProjectError("--design: header text supports normal or bold weight and none or underline decoration")
    content = _content(value["content"])
    if "intent" in content and (style["transform"] != "none" or style["character_spacing"]):
        raise ProjectError("--design: dynamic header text requires transform none and empty character_spacing")
    return {
        **found,
        "alignment": value["alignment"],
        "typography": {"fontStyle": "normal", "textDecoration": "none", **style},
        "content": content,
    }


def validate(entry: dict, given: object) -> list[dict]:
    if entry.get("status") != "captured":
        raise ProjectError("--design requires a captured header layer; set its regions and named text first")
    boxes = [tuple(item["box"]) for item in remaining(entry)]
    if given is None and not boxes:
        return []
    if not isinstance(given, list):
        raise ProjectError("--design for header is a list covering every element beyond its named title and subtitle")
    found, used = {}, set()
    for group in given:
        if not isinstance(group, dict) or set(group) != GROUP_KEYS:
            raise ProjectError("--design: each header group states exactly box, surface and items")
        box = _box(group["box"])
        if box is None or box not in boxes or box in found:
            why = "named twice" if box in found else f"not one of {sorted(map(list, boxes))}"
            raise ProjectError(f"--design: every header group must name one unique current unnamed element: {group['box']} is {why}")
        if not isinstance(group["items"], list) or not group["items"]:
            raise ProjectError("--design: every header group needs interpreted text or image children")
        found[box] = {"box": list(box), "surface": _surface(group["surface"], box), "items": [_item(item, box, used) for item in group["items"]]}
    if set(found) != set(boxes):
        raise ProjectError("--design: interpret every current header element beyond the named title and subtitle exactly once")
    return [found[box] for box in boxes]


def suggest(entry: dict) -> dict:
    measured = remaining(entry)
    return {
        "value": [{"box": list(item["box"]), "surface": {"background": None, "border": None, "radius": 0}, "items": []} for item in measured],
        "candidates": measured,
        "uncertainties": ["header_design"] if measured else [],
    }


def fingerprint(entry: dict) -> str:
    measured = [
        {
            **{key: item[key] for key in ("box", "fill", "around", "outline", "ink") if key in item},
            "parts": [{key: part[key] for key in ("box", "fill", "around", "outline", "ink") if key in part} for part in item.get("parts", [])],
        }
        for item in _elements(entry)
    ]
    data = {"design": entry.get("design"), "names": entry.get("names"), "elements": measured}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _entry(properties: dict, *, state: bool = False) -> list[dict]:
    return [{"properties": properties, **({"selector": {"id": "default"}} if state else {})}]


def _patch(layer, box: list):
    if min(box) < 0 or box[2] > layer.width or box[3] > layer.height:
        raise ProjectError("--design: header sample lies outside the layer canvas")
    patch = layer.crop(tuple(box))
    if "A" in patch.getbands() and patch.getchannel("A").getextrema()[0] < 255:
        raise ProjectError("--design: header sample includes an excluded or transparent layer area; correct its box")
    return patch


def _colour(layer, box: list, *, glyph: bool = False) -> str:
    _patch(layer, box)
    look = elements.look(layer, tuple(box))
    return look.get("ink", look["fill"]) if glyph else look["fill"]


def _compiled_surface(surface: dict, layer) -> dict:
    radius = surface["radius"]
    background = _colour(layer, surface["background"]) if surface["background"] else None
    border = _colour(layer, surface["border"]) if surface["border"] else None
    return {
        "objects": {
            "shape": _entry({"tileShape": "rectangle" if radius == 0 else "rectangleRoundedByPixel", "rectangleRoundedCurve": radius}),
            "fill": [
                {"properties": {"show": background is not None}},
                {"properties": {"transparency": 0, **({"fillColor": {"solid": background}} if background else {})}, "selector": {"id": "default"}},
            ],
            "outline": [
                {"properties": {"show": border is not None}},
                {"properties": {"weight": 1, **({"lineColor": {"solid": border}} if border else {})}, "selector": {"id": "default"}},
            ],
        },
        "container": {
            "title": _entry({"show": False}),
            "background": _entry({"show": False}),
            "border": _entry({"show": False, "radius": 0}),
            "dropShadow": _entry({"show": False}),
            "visualHeader": _entry({"show": False}),
            "padding": _entry(dict.fromkeys(("left", "top", "right", "bottom"), 0), state=True),
        },
    }


def _asset_name(identity: str) -> str:
    return f"header-{identity}.png"


def materialize(entry: dict, layer) -> list[dict]:
    groups = []
    for group in validate(entry, entry.get("design")):
        _patch(layer, group["box"])
        items = []
        for item in group["items"]:
            if item["kind"] == "image":
                _patch(layer, item["box"])
                compiled = {"asset": _asset_name(item["id"])}
            else:
                compiled = {
                    "style": {**item["typography"], "color": _colour(layer, item["box"], glyph=True), "alignment": item["alignment"]},
                    "content": deepcopy(item["content"]),
                }
            items.append({**{key: item[key] for key in ("id", "kind", "box")}, **compiled})
        groups.append({"box": list(group["box"]), "surface": _compiled_surface(group["surface"], layer), "items": items})
    return groups


def assets(entry: dict, layer, image) -> dict:
    found = {}
    for group in validate(entry, entry.get("design")):
        for item in group["items"]:
            if item["kind"] == "image":
                patch = _patch(layer, item["box"])
                found[_asset_name(item["id"])] = image.copy() if item["logo"] else patch
    return found


def logo_assets(entry: dict) -> list[str]:
    return [
        _asset_name(item["id"])
        for group in entry.get("design") or []
        if isinstance(group, dict)
        for item in group.get("items") or []
        if isinstance(item, dict) and item.get("kind") == "image" and item.get("logo") is True
    ]


def asset_names(entry: dict) -> list[str]:
    return [
        item["asset"]
        for group in entry.get("header_visuals", [])
        if isinstance(group, dict) and isinstance(group.get("items"), list)
        for item in group["items"]
        if isinstance(item, dict) and item.get("kind") == "image" and isinstance(item.get("asset"), str)
    ]


def _properties(objects: dict, name: str, state: bool = False) -> dict:
    entries = objects.get(name)
    if not isinstance(entries, list):
        return {}
    selector = {"id": "default"} if state else None
    for entry in entries:
        if isinstance(entry, dict) and entry.get("selector") == selector and isinstance(entry.get("properties"), dict):
            return entry["properties"]
    return {}


def _surface_problems(surface: dict, source: dict) -> list[str]:
    if not all(isinstance(surface.get(key), dict) for key in ("objects", "container")):
        return []
    objects, container = surface["objects"], surface["container"]
    radius = source["radius"]
    out = []
    if _properties(objects, "shape") != {"tileShape": "rectangle" if radius == 0 else "rectangleRoundedByPixel", "rectangleRoundedCurve": radius}:
        out.append("header surface must retain its interpreted shape and radius")
    for kind, sample, color in (("fill", "background", "fillColor"), ("outline", "border", "lineColor")):
        present = source[sample] is not None
        if _properties(objects, kind).get("show") is not present:
            out.append(f"header surface must retain its interpreted {sample} visibility")
        properties = _properties(objects, kind, True)
        if present:
            fill = properties.get(color)
            if not isinstance(fill, dict) or set(fill) != {"solid"} or not theme._colour(fill["solid"]):
                out.append(f"header surface {sample} needs its measured colour")
        if properties.get("transparency" if kind == "fill" else "weight") != (0 if kind == "fill" else 1):
            out.append(f"header surface {sample} must retain its compiled appearance")
    for key in ("title", "background", "border", "dropShadow", "visualHeader"):
        if _properties(container, key).get("show") is not False:
            out.append(f"header surface container {key} must be disabled")
    if _properties(container, "padding", True) != dict.fromkeys(("left", "top", "right", "bottom"), 0):
        out.append("header surface container must preserve zero padding")
    return out


def problems(entry: dict) -> list[str]:
    if entry.get("status") != "captured":
        return []
    try:
        chosen = validate(entry, entry.get("design"))
    except ProjectError as error:
        return [str(error)]
    records = entry.get("header_visuals")
    if not chosen and not records:
        return []
    out = []
    if entry.get("header_visuals_source") != fingerprint(entry):
        out.append("header visuals are missing or stale for the current staged interpretation")
    if not isinstance(records, list):
        return [*out, "header visuals must be a list of interpreted groups"]
    expected, seen = {tuple(group["box"]): group for group in chosen}, set()
    for group in records:
        if not isinstance(group, dict) or set(group) != {"box", "surface", "items"} or _box(group["box"]) not in expected:
            out.append("header visuals must name only current unnamed header boxes")
            continue
        box = tuple(group["box"])
        if box in seen:
            out.append("header visuals must name each group once")
        seen.add(box)
        surface = group["surface"]
        if not isinstance(surface, dict) or set(surface) != {"objects", "container"}:
            out.append("compiled header surface must contain objects and container")
        else:
            for key in ("objects", "container"):
                out += theme._object_problems(f"header.surface.{key}", surface[key])
            out += _surface_problems(surface, expected[box]["surface"])
        if not isinstance(group["items"], list):
            out.append("header visuals must retain the interpreted children")
            continue
        originals = {item["id"]: item for item in expected[box]["items"]}
        saved_ids = [item.get("id") for item in group["items"] if isinstance(item, dict)]
        if len(saved_ids) != len(originals) or any(not isinstance(identity, str) for identity in saved_ids) or set(saved_ids) != set(originals):
            out.append("header visuals must preserve every child exactly once")
        for item in group["items"]:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] not in originals:
                continue
            source = originals[item["id"]]
            keys = {"id", "kind", "box", "asset"} if source["kind"] == "image" else {"id", "kind", "box", "style", "content"}
            if set(item) != keys or any(item.get(key) != source[key] for key in ("id", "kind", "box")):
                out.append("header visuals must retain interpreted child identity, kind and geometry")
                continue
            if source["kind"] == "image":
                if item["asset"] != _asset_name(source["id"]):
                    out.append("header image must retain its generated source asset")
                continue
            if item["content"] != source["content"]:
                out.append("header text must retain its literal content or dynamic intent and binding")
            style = item["style"]
            if not isinstance(style, dict):
                out.append("header text style must be a mapping")
                continue
            if style.get("alignment") != source["alignment"] or any(style.get(key) != value for key, value in source["typography"].items()):
                out.append("header text must retain its interpreted typography and alignment")
            out += theme.text_run_problems({key: value for key, value in style.items() if key != "alignment"}, require_typography=True)
    if seen != set(expected):
        out.append("header visuals must cover exactly the current unnamed header elements")
    return out
