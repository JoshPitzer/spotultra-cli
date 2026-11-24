from ..... import config, datafiles
from .....core.design import elements
from .....core.report import figure_components, pbir
from . import design


def _text_properties(role: dict, canvas) -> dict:
    keys, names = design.records(), pbir.names()
    role_keys, element = keys["figure_role"], keys["element"]
    props, style_keys, named = names["properties"], names["text_style"], names["text_style_values"]
    look = elements.look(canvas, tuple(role[role_keys["box"]]))
    typography = role[role_keys["typography"]]
    weight = typography[style_keys["font_weight"]]
    return {
        props["font_family"]: typography[style_keys["font_family"]],
        props["font_size"]: pbir.points(typography[style_keys["font_size"]]),
        props["font_color"]: {names["fill"]["solid"]: look.get(element["ink"], look[element["fill"]])},
        props["bold"]: weight == named["bold"],
        props["italic"]: typography[style_keys["font_style"]] in named["slanted"],
        props["underline"]: typography[style_keys["text_decoration"]] == named["underline"],
        props["horizontal_alignment"]: role[role_keys["alignment"]],
    }


def _entry(properties: dict) -> list[dict]:
    names = pbir.names()
    objects = names["objects"]
    return [{objects["properties"]: properties, objects["selector"]: {names["selector"]["id"]: names["selector_values"]["default"]}}]


def _compiled_child(component: dict, canvas) -> dict:
    keys, names, values = design.records(), pbir.names(), config.data(*datafiles.REPORT_FIGURES)
    child_keys, fill = keys["figure_component"], keys["element"]["fill"]
    roles = values["roles"]
    child = {key: component[child_keys[key]] for key in ("role", "box", "id")}
    role = child["role"]
    if role in figure_components.TEXT_ROLES:
        child["text"] = _text_properties(component, canvas)
        if child_keys["ink"] in component:
            child["text"][names["properties"]["font_color"]] = {names["fill"]["solid"]: elements.look(canvas, tuple(component[child_keys["ink"]]))[fill]}
    if role in tuple(roles[name] for name in values["filled_roles"]):
        child["fill"] = elements.look(canvas, tuple(component.get(child_keys["fill"], component[child_keys["box"]])))[fill]
    if role == roles["progress"]:
        child["track"] = elements.look(canvas, tuple(component[child_keys["track"]]))[fill]
    if role == roles["status"]:
        child["radius"] = component[child_keys["radius"]]
    if role == roles["unsupported"]:
        child["reason"] = component[child_keys["reason"]]
    return child


def materialize(entry: dict, canvas) -> list[dict]:
    keys, names = design.records(), pbir.names()
    choice, role_keys, element, styled = keys["figure_design"], keys["figure_role"], keys["element"], keys["style_record"]
    named, props, solid, shapes = names["objects"], names["properties"], names["fill"]["solid"], names["tile_shape_values"]
    show, entry_key = props["show"], named["properties"]
    unchanged = config.data(*datafiles.REPORT_PBIR)["text"]["transforms"]["none"]
    designs = design.validate(entry, entry.get(keys["target"]["design"]))
    found = []
    for chosen in designs:
        look = elements.look(canvas, tuple(chosen[choice["box"]]))
        radius, padding, label = chosen[choice["radius"]], chosen[choice["padding"]], chosen[choice["label"]]
        objects = _card_objects(chosen, canvas, look, radius, padding, label, choice, element, named, props, solid, shapes, show)
        container = _card_container(chosen, look, radius, choice, element, named, props, solid, show, entry_key)
        found.append(
            {
                styled["box"]: list(chosen[choice["box"]]),
                styled["style"]: {
                    "objects": objects,
                    "container": container,
                    "label_text": {
                        key: label[role_keys["typography"]][key] if label else (unchanged if key == "transform" else "")
                        for key in ("transform", "character_spacing")
                    },
                },
            }
        )
        if chosen.get(choice["components"]):
            found[-1][styled["style"]].update(
                components=[_compiled_child(component, canvas) for component in chosen[choice["components"]]],
                value_box=list(chosen[choice["value"]][role_keys["box"]]),
                label_box=list(label[role_keys["box"]]) if label else None,
            )
    return found


def _card_objects(chosen, canvas, look, radius, padding, label, choice, element, named, props, solid, shapes, show) -> dict:
    objects = {
        named["value"]: _entry(_text_properties(chosen[choice["value"]], canvas)),
        named["label"]: _entry(
            {
                show: label is not None,
                props["position"]: chosen[choice["label_position"]],
                props["match_value_alignment"]: False,
                **(_text_properties(label, canvas) if label else {}),
            }
        ),
        named["spacing"]: _entry({props["vertical_spacing"]: chosen[choice["spacing"]]}),
        named["padding"]: _entry({props["padding_uniform"]: padding, props["padding_individual"]: False}),
        named["layout"]: _entry(
            {
                props["alignment"]: chosen[choice["vertical_alignment"]],
                props["padding_uniform"]: 0,
                props["padding_individual"]: False,
                props["background_show"]: True,
                props["background_fill_color"]: {solid: look[element["fill"]]},
                props["background_transparency"]: 0,
            }
        ),
        named["fill_custom"]: _entry({show: True, props["fill_color"]: {solid: look[element["fill"]]}, props["transparency"]: 0}),
        named["shape_custom_rectangle"]: _entry(
            {props["tile_shape"]: shapes["rectangle"] if radius == 0 else shapes["rounded"], props["rectangle_rounded_curve"]: radius}
        ),
        named["outline"]: _entry({show: False}),
        named["shadow_custom"]: _entry({show: chosen[choice["shadow"]]}),
    }
    return objects


def _card_container(chosen, look, radius, choice, element, named, props, solid, show, entry_key) -> dict:
    container = {
        named["background"]: [{entry_key: {show: True, props["color"]: {solid: look[element["fill"]]}, props["transparency"]: 0}}],
        named["border"]: [
            {
                entry_key: {
                    show: bool(look.get(element["outline"])),
                    props["radius"]: radius,
                    **({props["color"]: {solid: look[element["outline"]]}} if look.get(element["outline"]) else {}),
                }
            }
        ],
        named["drop_shadow"]: [{entry_key: {show: chosen[choice["shadow"]]}}],
        named["padding"]: _entry({props[side]: 0 for side in ("left", "top", "right", "bottom")}),
    }
    return container
