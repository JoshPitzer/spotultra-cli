from copy import deepcopy

from ..... import config, datafiles
from .....core.design import elements
from .....core.report import pbir
from .....errors import ProjectError
from . import design


def _entry(properties: dict, *, state: bool = False) -> list[dict]:
    names = pbir.names()
    selector = {names["objects"]["selector"]: {names["selector"]["id"]: names["selector_values"]["default"]}} if state else {}
    return [{names["objects"]["properties"]: properties, **selector}]


def _patch(layer, box: list):
    if min(box) < 0 or box[2] > layer.width or box[3] > layer.height:
        raise ProjectError(design.messages()["outside"])
    patch = layer.crop(tuple(box))
    if "A" in patch.getbands() and patch.getchannel("A").getextrema()[0] < 255:
        raise ProjectError(design.messages()["transparent"])
    return patch


def _colour(layer, box: list, *, glyph: bool = False) -> str:
    _patch(layer, box)
    keys = design.records()["element"]
    look = elements.look(layer, tuple(box))
    return look.get(keys["ink"], look[keys["fill"]]) if glyph else look[keys["fill"]]


def _compiled_surface(surface: dict, layer) -> dict:
    names, keys = pbir.names(), design.records()["header_surface"]
    objects, props, solid = names["objects"], names["properties"], names["fill"]["solid"]
    entry, show, selector = objects["properties"], props["show"], objects["selector"]
    identity, default = names["selector"]["id"], names["selector_values"]["default"]
    radius = surface[keys["radius"]]
    background = _colour(layer, surface[keys["background"]]) if surface[keys["background"]] else None
    border = _colour(layer, surface[keys["border"]]) if surface[keys["border"]] else None
    shape = names["tile_shape_values"]["rectangle"] if radius == 0 else names["tile_shape_values"]["rounded"]
    return {
        "objects": {
            objects["shape"]: _entry({props["tile_shape"]: shape, props["rectangle_rounded_curve"]: radius}),
            objects["fill"]: [
                {entry: {show: background is not None}},
                {entry: {props["transparency"]: 0, **({props["fill_color"]: {solid: background}} if background else {})}, selector: {identity: default}},
            ],
            objects["outline"]: [
                {entry: {show: border is not None}},
                {entry: {props["weight"]: 1, **({props["line_color"]: {solid: border}} if border else {})}, selector: {identity: default}},
            ],
        },
        "container": {
            objects["title"]: _entry({show: False}),
            objects["background"]: _entry({show: False}),
            objects["border"]: _entry({show: False, props["radius"]: 0}),
            objects["drop_shadow"]: _entry({show: False}),
            objects["visual_header"]: _entry({show: False}),
            objects["padding"]: _entry(dict.fromkeys((props["left"], props["top"], props["right"], props["bottom"]), 0), state=True),
        },
    }


def asset_file(identity: str) -> str:
    return design.records()["stage_files"]["header_asset"].format(identity=identity)


def materialize(entry: dict, layer) -> list[dict]:
    keys = design.records()
    styled, group_keys, item_keys = keys["style_record"], keys["header_design"], keys["header_item"]
    image, color = config.data(*datafiles.REPORT_HEADERS)["item_kinds"]["image"], pbir.names()["text_style"]["color"]
    groups = []
    for group in design.validate(entry, entry.get(keys["target"]["design"])):
        _patch(layer, group[group_keys["box"]])
        items = []
        for item in group[group_keys["items"]]:
            if item[item_keys["kind"]] == image:
                _patch(layer, item[item_keys["box"]])
                compiled = {"asset": asset_file(item[item_keys["id"]])}
            else:
                compiled = {
                    "style": {
                        **item[item_keys["typography"]],
                        color: _colour(layer, item[item_keys["box"]], glyph=True),
                        "alignment": item[item_keys["alignment"]],
                    },
                    "content": deepcopy(item[item_keys["content"]]),
                }
            items.append({**{key: item[item_keys[key]] for key in ("id", "kind", "box")}, **compiled})
        groups.append(
            {
                styled["box"]: list(group[group_keys["box"]]),
                styled["surface"]: _compiled_surface(group[group_keys["surface"]], layer),
                styled["items"]: items,
            }
        )
    return groups


def assets(entry: dict, layer, image) -> dict:
    keys = design.records()
    group_keys, item_keys = keys["header_design"], keys["header_item"]
    kind = config.data(*datafiles.REPORT_HEADERS)["item_kinds"]["image"]
    found = {}
    for group in design.validate(entry, entry.get(keys["target"]["design"])):
        for item in group[group_keys["items"]]:
            if item[item_keys["kind"]] == kind:
                patch = _patch(layer, item[item_keys["box"]])
                found[asset_file(item[item_keys["id"]])] = image.copy() if item[item_keys["logo"]] else patch
    return found


def logo_assets(entry: dict) -> list[str]:
    keys = design.records()
    group_keys, item_keys = keys["header_design"], keys["header_item"]
    image = config.data(*datafiles.REPORT_HEADERS)["item_kinds"]["image"]
    return [
        asset_file(item[item_keys["id"]])
        for group in entry.get(keys["target"]["design"]) or []
        if isinstance(group, dict)
        for item in group.get(group_keys["items"]) or []
        if isinstance(item, dict) and item.get(item_keys["kind"]) == image and item.get(item_keys["logo"]) is True
    ]


def asset_names(entry: dict) -> list[str]:
    keys = design.records()
    styled, image = keys["style_record"], config.data(*datafiles.REPORT_HEADERS)["item_kinds"]["image"]
    return [
        item["asset"]
        for group in entry.get(keys["target"]["header_visuals"], [])
        if isinstance(group, dict) and isinstance(group.get(styled["items"]), list)
        for item in group[styled["items"]]
        if isinstance(item, dict) and item.get("kind") == image and isinstance(item.get("asset"), str)
    ]
