import re

from ... import config, datafiles
from . import pbir

IDENTIFIER = re.compile(config.data(*datafiles.REPORT_HEADERS)["identifier"])


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_REPORT)["headers"]


def binding_problems(value: object) -> list[str]:
    return [] if value is None or (isinstance(value, str) and value.strip()) else [_texts()["binding"]]


def content_problems(value: object) -> list[str]:
    texts, keys = _texts(), config.data(*datafiles.REPORT_HEADERS)["content_keys"]
    if not isinstance(value, dict):
        return [texts["content"]]
    if set(value) == {keys["text"]}:
        return [] if isinstance(value[keys["text"]], str) else [texts["literal"]]
    if set(value) != {keys["intent"], keys["binding"], keys["preview"]}:
        return [texts["dynamic"]]
    out = binding_problems(value[keys["binding"]])
    if not isinstance(value[keys["intent"]], str) or not value[keys["intent"]].strip():
        out.append(texts["intent"])
    if not isinstance(value[keys["preview"]], str) or not value[keys["preview"]].strip():
        out.append(texts["preview"])
    return out


def definition_problems(value: object, outer: list | tuple | None = None) -> list[str]:
    texts, values, vocab = _texts(), config.data(*datafiles.REPORT_HEADERS), pbir.names()
    shape, entry, kinds = vocab["objects"]["shape"], vocab["objects"]["properties"], values["item_kinds"]
    parts, faces, keys = values["definition_keys"], values["surface_keys"], values["item_keys"]
    if not isinstance(value, dict) or set(value) != {parts["surface"], parts["items"]}:
        return [texts["definition"]]
    out = []
    surface = value[parts["surface"]]
    if (
        not isinstance(surface, dict)
        or set(surface) != {faces["objects"], faces["container"]}
        or any(not isinstance(surface.get(key), dict) for key in (faces["objects"], faces["container"]))
    ):
        out.append(texts["surface"])
    else:
        entries = surface[faces["objects"]].get(shape, [])
        if not isinstance(entries, list):
            out.append(texts["shape"])
        else:
            for item in entries:
                if not isinstance(item, dict) or not isinstance(item.get(entry), dict):
                    out.append(texts["shape_properties"])
                    continue
                for key in vocab["shape"]["radii"]:
                    radius = item[entry].get(key)
                    reference = isinstance(radius, str) and re.fullmatch(values["reference"], radius)
                    if key in item[entry] and not reference and (type(radius) is not int or radius < 0):
                        out.append(texts["radius"].format(key=key))
    if not isinstance(value[parts["items"]], list) or not value[parts["items"]]:
        return [*out, texts["items"]]
    seen = set()
    for index, item in enumerate(value[parts["items"]]):
        where = texts["item"].format(index=index)
        if not isinstance(item, dict) or item.get(keys["kind"]) not in kinds.values():
            out.append(texts["kind"].format(where=where))
            continue
        required = {keys[name] for name in values["text_item_keys" if item[keys["kind"]] == kinds["text"] else "image_item_keys"]}
        _definition_item_problems(item, required, where, seen, outer, texts, kinds, vocab, out)
    return out


def _definition_item_problems(item, required, where, seen, outer, texts, kinds, vocab, out) -> None:
    if set(item) != required:
        out.append(config.data(*datafiles.MESSAGES_CORE_REPORT)["items"]["must_contain"].format(where=where, keys=config.listed(sorted(required))))
        return
    identity = item["id"]
    if not isinstance(identity, str) or not IDENTIFIER.fullmatch(identity):
        out.append(config.data(*datafiles.MESSAGES_CORE_REPORT)["items"]["id"].format(where=where))
    elif identity in seen:
        out.append(texts["unique"].format(where=where))
    else:
        seen.add(identity)
    box = item["box"]
    if not isinstance(box, list) or len(box) != 4 or any(type(number) is not int for number in box) or box[0] >= box[2] or box[1] >= box[3]:
        out.append(texts["box"].format(where=where))
    elif outer is not None and not (outer[0] <= box[0] < box[2] <= outer[2] and outer[1] <= box[1] < box[3] <= outer[3]):
        out.append(texts["inside"].format(where=where))
    if item["kind"] == kinds["text"]:
        if not isinstance(item["style"], dict):
            out.append(texts["style"].format(where=where))
        elif item["style"].get("alignment") not in vocab["alignment_values"].values():
            out.append(texts["alignment"].format(where=where))
        out += [texts["problem"].format(where=where, problem=problem) for problem in content_problems(item["content"])]
        if (
            isinstance(item["content"], dict)
            and "intent" in item["content"]
            and isinstance(item["style"], dict)
            and (item["style"].get("transform") != config.data(*datafiles.REPORT_PBIR)["text"]["transforms"]["none"] or item["style"].get("character_spacing"))
        ):
            out.append(texts["dynamic_style"].format(where=where))
    elif not isinstance(item["asset"], str) or not item["asset"] or "/" in item["asset"] or "\\" in item["asset"] or item["asset"] in (".", ".."):
        out.append(texts["asset"].format(where=where))


def transparent_container() -> dict:
    objects, props = pbir.names()["objects"], pbir.names()["properties"]
    entry, show = objects["properties"], props["show"]
    return pbir.styled(
        {
            objects["title"]: [{entry: {show: False}}],
            objects["background"]: [{entry: {show: False}}],
            objects["border"]: [{entry: {show: False, props["radius"]: 0}}],
            objects["drop_shadow"]: [{entry: {show: False}}],
            objects["visual_header"]: [{entry: {show: False}}],
            objects["padding"]: [{entry: {props["left"]: 0, props["right"]: 0, props["top"]: 0, props["bottom"]: 0}}],
        }
    )


def surface(value: dict) -> dict:
    vocab = pbir.names()
    shape, entry, query, visual = vocab["objects"]["shape"], vocab["objects"]["properties"], vocab["query"], vocab["visual_config"]
    objects = pbir.styled(value["objects"])
    for source, written in zip(value["objects"].get(shape, []), objects.get(shape, []), strict=True):
        for key in vocab["shape"]["radii"]:
            if key in source.get(entry, {}):
                integer = vocab["literals"]["integer"].format(value=source[entry][key])
                written[entry][key] = {query["expr"]: {query["literal"]: {query["value"]: integer}}}
    return {
        visual["visual_type"]: vocab["visual_types"]["shape"],
        visual["query"]: {vocab["visual_query"]["query_state"]: {}},
        visual["objects"]: objects,
        visual["container_objects"]: pbir.styled(value["container"]),
    }


def stretched_image(asset: str) -> dict:
    vocab = pbir.names()
    keys, written, visual, props = vocab["image_source"], vocab["image_values"], vocab["visual_config"], vocab["properties"]
    entry = vocab["objects"]["properties"]
    source = {keys["name"]: pbir.literal(asset), keys["url"]: pbir.resource(asset), keys["scaling"]: pbir.literal(written["scaling"])}
    return {
        visual["visual_type"]: vocab["visual_types"]["image"],
        visual["objects"]: {vocab["objects"]["image"]: [{entry: {props["source_file"]: {keys["image"]: source}, props["fit"]: pbir.literal(written["fit"])}}]},
        visual["container_objects"]: transparent_container(),
    }


def child(item: dict, text: str | None = None, ref=None) -> dict:
    vocab = pbir.names()
    objects, props, visual, types = vocab["objects"], vocab["properties"], vocab["visual_config"], vocab["visual_types"]
    entry = objects["properties"]
    container = transparent_container()
    if item["kind"] == config.data(*datafiles.REPORT_HEADERS)["item_kinds"]["image"]:
        return {
            visual["visual_type"]: types["image"],
            visual["objects"]: {
                objects["general"]: [{entry: {props["image_url"]: pbir.resource(item["asset"])}}],
                objects["image_scaling"]: [{entry: {props["image_scaling_type"]: pbir.literal(vocab["image_values"]["image_scaling"])}}],
            },
            visual["container_objects"]: container,
        }
    style, left = item["style"], vocab["alignment_values"]["left"]
    if ref is None:
        run, paragraph = {key: value for key, value in style.items() if key != "alignment"}, vocab["paragraph"]
        paragraphs = [
            {paragraph["text_runs"]: [pbir.run(line, run)], paragraph["horizontal_text_alignment"]: style.get("alignment", left)}
            for line in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
        ]
        return {
            visual["visual_type"]: types["textbox"],
            visual["objects"]: {objects["general"]: [{entry: {props["paragraphs"]: paragraphs}}]},
            visual["container_objects"]: container,
        }
    keys, written = vocab["text_style"], vocab["text_style_values"]
    properties = {
        props["font_family"]: style[keys["font_family"]],
        props["font_size"]: pbir.points(style[keys["font_size"]]),
        props["font_color"]: {vocab["fill"]["solid"]: style[keys["color"]]},
        props["bold"]: style.get(keys["font_weight"]) == written["bold"],
        props["italic"]: style.get(keys["font_style"]) in written["slanted"],
        props["underline"]: style.get(keys["text_decoration"]) == written["underline"],
        props["horizontal_alignment"]: style.get("alignment", left),
        props["text_wrap"]: True,
        props["label_display_units"]: 0,
    }
    selector, identity, default = objects["selector"], vocab["selector"]["id"], vocab["selector_values"]["default"]
    native = {
        objects["value"]: [{entry: properties, selector: {identity: default}}],
        objects["label"]: [{entry: {props["show"]: False}, selector: {identity: default}}],
        objects["outline"]: [{entry: {props["show"]: False}, selector: {identity: default}}],
        objects["padding"]: [{entry: {props["padding_uniform"]: 0, props["padding_individual"]: False}, selector: {identity: default}}],
        objects["layout"]: [{entry: {props["background_show"]: False, props["padding_uniform"]: 0}, selector: {identity: default}}],
        objects["shadow_custom"]: [{entry: {props["show"]: False}, selector: {identity: default}}],
    }
    query = vocab["visual_query"]
    return {
        visual["visual_type"]: types["card"],
        visual["query"]: {query["query_state"]: {vocab["visual_roles"]["data"]: {query["projections"]: [ref.projection()]}}},
        visual["objects"]: pbir.styled(native),
        visual["container_objects"]: container,
    }
