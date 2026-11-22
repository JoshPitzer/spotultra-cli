import re

from ... import config
from . import pbir

MESSAGES_PATH = ("messages", "core", "report.yaml")
IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")


def binding_problems(value: object) -> list[str]:
    return [] if value is None or (isinstance(value, str) and value.strip()) else ["binding must be a nonempty measure name or null"]


def content_problems(value: object) -> list[str]:
    if not isinstance(value, dict):
        return ["content must contain literal text or intent, binding and preview"]
    if set(value) == {"text"}:
        return [] if isinstance(value["text"], str) else ["literal text must be a string"]
    if set(value) != {"intent", "binding", "preview"}:
        return ["dynamic content must contain intent, binding and preview"]
    out = binding_problems(value["binding"])
    if not isinstance(value["intent"], str) or not value["intent"].strip():
        out.append("dynamic intent must be descriptive text")
    if not isinstance(value["preview"], str) or not value["preview"].strip():
        out.append("dynamic preview must be explicit sample text")
    return out


def definition_problems(value: object, outer: list | tuple | None = None) -> list[str]:
    if not isinstance(value, dict) or set(value) != {"surface", "items"}:
        return ["header must contain surface and items"]
    out = []
    surface = value["surface"]
    if (
        not isinstance(surface, dict)
        or set(surface) != {"objects", "container"}
        or any(not isinstance(surface.get(key), dict) for key in ("objects", "container"))
    ):
        out.append("header.surface must contain native objects and container mappings")
    else:
        shape = surface["objects"].get("shape", [])
        if not isinstance(shape, list):
            out.append("header.surface shape must be a native entries list")
        else:
            for item in shape:
                if not isinstance(item, dict) or not isinstance(item.get("properties"), dict):
                    out.append("header.surface shape must contain native properties")
                    continue
                for key in ("rectangleRoundedCurve", "roundEdge"):
                    radius = item["properties"].get(key)
                    reference = isinstance(radius, str) and re.fullmatch(r"\{\{[^{}]+\}\}", radius)
                    if key in item["properties"] and not reference and (type(radius) is not int or radius < 0):
                        out.append(f"header.surface shape {key} must be a whole number zero or above")
    if not isinstance(value["items"], list) or not value["items"]:
        return [*out, "header.items must be a nonempty list"]
    seen = set()
    for index, item in enumerate(value["items"]):
        where = f"header.items[{index}]"
        if not isinstance(item, dict) or item.get("kind") not in ("text", "image"):
            out.append(f"{where}.kind must be text or image")
            continue
        required = {"id", "kind", "box", "style", "content"} if item["kind"] == "text" else {"id", "kind", "box", "asset"}
        if set(item) != required:
            out.append(config.data(*MESSAGES_PATH)["items"]["must_contain"].format(where=where, keys=config.listed(sorted(required))))
            continue
        identity = item["id"]
        if not isinstance(identity, str) or not IDENTIFIER.fullmatch(identity):
            out.append(f"{where}.id must start with a letter and contain only letters, numbers, underscores or hyphens")
        elif identity in seen:
            out.append(f"{where}.id must be unique")
        else:
            seen.add(identity)
        box = item["box"]
        if not isinstance(box, list) or len(box) != 4 or any(type(number) is not int for number in box) or box[0] >= box[2] or box[1] >= box[3]:
            out.append(f"{where}.box must have four whole pixel coordinates and positive width and height")
        elif outer is not None and not (outer[0] <= box[0] < box[2] <= outer[2] and outer[1] <= box[1] < box[3] <= outer[3]):
            out.append(f"{where}.box must lie inside its header slot")
        if item["kind"] == "text":
            if not isinstance(item["style"], dict):
                out.append(f"{where}.style must be a text style mapping")
            elif item["style"].get("alignment") not in ("left", "center", "right"):
                out.append(f"{where}.style.alignment must be left, center or right")
            out += [f"{where}.{problem}" for problem in content_problems(item["content"])]
            if (
                isinstance(item["content"], dict)
                and "intent" in item["content"]
                and isinstance(item["style"], dict)
                and (item["style"].get("transform") != "none" or item["style"].get("character_spacing"))
            ):
                out.append(f"{where}: dynamic text requires transform none and empty character_spacing")
        elif not isinstance(item["asset"], str) or not item["asset"] or "/" in item["asset"] or "\\" in item["asset"] or item["asset"] in (".", ".."):
            out.append(f"{where}.asset must name a registered image asset")
    return out


def transparent_container() -> dict:
    return pbir.styled(
        {
            "title": [{"properties": {"show": False}}],
            "background": [{"properties": {"show": False}}],
            "border": [{"properties": {"show": False, "radius": 0}}],
            "dropShadow": [{"properties": {"show": False}}],
            "visualHeader": [{"properties": {"show": False}}],
            "padding": [{"properties": {"left": 0, "right": 0, "top": 0, "bottom": 0}}],
        }
    )


def surface(value: dict) -> dict:
    objects = pbir.styled(value["objects"])
    for source, written in zip(value["objects"].get("shape", []), objects.get("shape", []), strict=True):
        for key in ("rectangleRoundedCurve", "roundEdge"):
            if key in source.get("properties", {}):
                written["properties"][key] = {"expr": {"Literal": {"Value": f"{source['properties'][key]}L"}}}
    return {"visualType": "shape", "query": {"queryState": {}}, "objects": objects, "visualContainerObjects": pbir.styled(value["container"])}


def stretched_image(asset: str) -> dict:
    source = {"name": pbir.literal(asset), "url": pbir.resource(asset), "scaling": pbir.literal("Normal")}
    return {
        "visualType": "image",
        "objects": {"image": [{"properties": {"sourceFile": {"image": source}, "fit": pbir.literal("Stretch")}}]},
        "visualContainerObjects": transparent_container(),
    }


def child(item: dict, text: str | None = None, ref=None) -> dict:
    container = transparent_container()
    if item["kind"] == "image":
        return {
            "visualType": "image",
            "objects": {
                "general": [{"properties": {"imageUrl": pbir.resource(item["asset"])}}],
                "imageScaling": [{"properties": {"imageScalingType": pbir.literal("Fit")}}],
            },
            "visualContainerObjects": container,
        }
    style = item["style"]
    if ref is None:
        run = {key: value for key, value in style.items() if key != "alignment"}
        paragraphs = [
            {"textRuns": [pbir.run(line, run)], "horizontalTextAlignment": style.get("alignment", "left")}
            for line in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
        ]
        return {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": paragraphs}}]},
            "visualContainerObjects": container,
        }
    properties = {
        "fontFamily": style["fontFamily"],
        "fontSize": pbir.points(style["fontSize"]),
        "fontColor": {"solid": style["color"]},
        "bold": style.get("fontWeight") == "bold",
        "italic": style.get("fontStyle") in ("italic", "oblique"),
        "underline": style.get("textDecoration") == "underline",
        "horizontalAlignment": style.get("alignment", "left"),
        "textWrap": True,
        "labelDisplayUnits": 0,
    }
    objects = {
        "value": [{"properties": properties, "selector": {"id": "default"}}],
        "label": [{"properties": {"show": False}, "selector": {"id": "default"}}],
        "outline": [{"properties": {"show": False}, "selector": {"id": "default"}}],
        "padding": [{"properties": {"paddingUniform": 0, "paddingIndividual": False}, "selector": {"id": "default"}}],
        "layout": [{"properties": {"backgroundShow": False, "paddingUniform": 0}, "selector": {"id": "default"}}],
        "shadowCustom": [{"properties": {"show": False}, "selector": {"id": "default"}}],
    }
    return {
        "visualType": "cardVisual",
        "query": {"queryState": {"Data": {"projections": [ref.projection()]}}},
        "objects": pbir.styled(objects),
        "visualContainerObjects": container,
    }
