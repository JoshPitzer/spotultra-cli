import io
from functools import partial
from pathlib import Path

from PIL import Image

from .... import config, datafiles
from ....core import settings, storage, visual_vocabulary
from ....core.catalog import content as catalog_content
from ....core.catalog import layout as catalog_layout
from ....core.catalog import logos as catalog_logos
from ....core.catalog import roots as catalog_roots
from ....core.catalog import templates as catalog_templates
from ....core.report import regions, slots
from ....errors import ProjectError
from ....exchange import layout
from . import colours


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["templates"]["from_example"]


def _records() -> dict:
    return config.data(*datafiles.EXAMPLE_RECORDS)


def _pbir() -> dict:
    return config.data(*datafiles.FORMATS_PBIR)


def arrange(folder: Path, found: dict, logo: bytes | None = None) -> dict:
    return catalog_templates.update_report_template(
        folder, partial(transfer, folder=folder, current=catalog_content.read_report_template(folder), found=found, logo=logo)
    )


def logo_png(root: Path, name: str | None) -> bytes:
    path = catalog_logos.logo(root, name)
    if path.suffix.lower() == catalog_layout.PNG_SUFFIX:
        return path.read_bytes()
    if path.suffix.lower() == catalog_layout.SVG_SUFFIX:
        raise ProjectError(_messages()["logo_type"].format(file=path.name))
    out = io.BytesIO()
    with Image.open(path) as image:
        image.convert("RGBA").save(out, format=_records()["stage_files"]["image_format"])
    return out.getvalue()


def transfer(destination: Path, *, folder: Path, current: dict, found: dict, logo: bytes | None = None) -> dict:
    values = {"layout": slots.arranged(found["size"], found["regions"])}
    records = _records()
    roles, styled = records["designs"], records["style_record"]
    bound = visual_vocabulary.read(catalog_roots.catalog_root(), template=current)
    overrides = _slicer_overrides(found, bound.modes)
    navigation = {tuple(item["box"]): item["style"] for item in (found.get("navigation") or {}).get("items", [])}
    figures = {tuple(item[styled["box"]]): item[styled["style"]] for item in found.get("figures", [])}
    controls = {tuple(item[styled["box"]]): {"items": item[styled["items"]]} for item in found.get("controls", [])}
    visuals = _visual_overrides(found, bound.registry)
    selected = {style["visual"] for style in visuals.values()}
    additions = {name: bound.registry[name] for name in selected if name not in current["visuals"]}
    if additions:
        values["visuals"] = additions
    mode_additions = {
        style["mode"]: bound.modes[style["mode"]]
        for style in overrides.values()
        if style.get("mode") and style["mode"] not in current["rules"]["slicers"]["modes"]
    }
    if mode_additions:
        values["rules"] = {"slicers": {"modes": mode_additions}}
    headers = {tuple(item[styled["box"]]): {"surface": item[styled["surface"]], "items": item[styled["items"]]} for item in found.get("headers", [])}
    _place_slots(values, roles, navigation, overrides, figures, controls, visuals, headers)
    _theme_values(found, current, values)
    if found["navigation"] and not navigation:
        objects = _pbir()["objects"]
        look = _navigation_look(current["styles"]["navigation"].get("objects") or {}, found["navigation"])
        held = [slot for slot in values["layout"]["slots"] if slot["role"] == roles["navigation"]]
        if len(held) == 1:
            look[objects["layout"]] = [{objects["properties"]: _navigation_grid(held[0], found.get("navigation_samples") or [])}]
        values.setdefault("styles", {})["navigation"] = {"objects": look}
    changes = _write_template(found, logo, current, folder, values, destination)
    names = layout.names()
    return {
        names["template_result"]["example"]: found["example"],
        **({names["template_record"]["example_source"]: found["example_source"]} if "example_source" in found else {}),
        **changes,
    }


def _place_slots(values, roles, navigation, overrides, figures, controls, visuals, headers) -> None:
    for slot in values["layout"]["slots"]:
        box = (slot["x"], slot["y"], slot["x"] + slot["width"], slot["y"] + slot["height"])
        if slot["role"] == roles["navigation"] and box in navigation:
            slot["navigation"] = navigation[box]
        if slot["role"] == roles["slicer"] and box in overrides:
            slot["slicer"] = overrides[box]
        if slot["role"] == roles["figure"] and box in figures:
            slot["figure"] = figures[box]
        if slot["role"] == roles["control"] and box in controls:
            slot["control"] = controls[box]
        if slot["role"] == roles["visual"] and box in visuals:
            slot["visual"] = visuals[box]
        if slot["role"] == roles["header"]:
            if box not in headers:
                raise ProjectError(_messages()["header_undefined"])
            slot["header"] = headers[box]


def _theme_values(found, current, values) -> None:
    if found["colour"]:
        values["theme"] = {"colors": {"canvas": found["colour"]}}
    if found["text_runs"]:
        values.setdefault("styles", {})["text_runs"] = found["text_runs"]
    if found["palette"]:
        base, held = settings.palette_baseline(catalog_roots.catalog_root()), current["theme"]
        followed = {}
        for name, original in base["colors"].items():
            texts = [held["colors"][text] for text in ("ink", "panel") if text != name]
            if held["colors"].get(name) in (original, colours.readable(colours.mixed(original, base["primary"], held["data_colors"][0]), original, texts)):
                followed[name] = colours.readable(colours.mixed(original, base["primary"], found["palette"][0]), original, texts)
        values["theme"] = {"data_colors": found["palette"], "colors": {**followed, **values.get("theme", {}).get("colors", {})}}
    if found["background"] or found["colour"]:
        values["layout"]["canvas"]["background"] = {"image": found["background"] or regions.NONE}


def _write_template(found, logo, current, folder, values, destination) -> dict:
    captured = dict(found.get("assets", {}))
    for name in found.get("logo_assets", []):
        if logo is not None:
            captured[name] = logo
        elif name in current["assets"]:
            captured[name] = current["assets"][name]
    template = {**current, "assets": {**current["assets"], **captured}}
    changes = settings.write_values(folder, values, template, destination)
    for name, data in captured.items():
        target = storage.child_path(destination / catalog_layout.ASSETS_DIR, name)
        if target.suffix.lower() not in catalog_layout.IMAGE_SUFFIXES or target.is_symlink():
            raise ProjectError(_messages()["asset_name"].format(name=name))
        target.write_bytes(data)
    return changes


def _slicer_overrides(found: dict, modes: dict) -> dict:
    out, styled = {}, _records()["style_record"]
    for chosen in found.get("slicers", []):
        style = chosen[styled["style"]]
        mode = style.get("mode")
        if mode is not None and mode not in modes:
            raise ProjectError(_messages()["slicer_mode"].format(mode=mode, modes=config.listed(modes)))
        out[tuple(chosen[styled["box"]])] = style
    return out


def _visual_overrides(found: dict, registry: dict) -> dict:
    out, styled = {}, _records()["style_record"]
    for chosen in found.get("visuals", []):
        style = chosen[styled["style"]]
        if style.get("visual") not in registry or registry[style["visual"]]["style"] != style["kind"]:
            raise ProjectError(_messages()["visual_identity"])
        out[tuple(chosen[styled["box"]])] = style
    return out


def _navigation_look(held: dict, states: dict) -> dict:
    pbir, state_names = _pbir(), _records()["navigation_states"]
    objects, properties = pbir["objects"], pbir["properties"]
    outline, filled, font_color, show, solid = objects["outline"], objects["fill"], properties["font_color"], properties["show"], pbir["fill"]["solid"]
    lettered, selectors = objects["text"], pbir["selector_values"]
    normal, selected = states[state_names["normal"]], states[state_names["selected"]]
    by_state = {
        **({selectors["default"]: normal, selectors["hover"]: normal} if normal else {}),
        **({"selected": selected} if selected else {}),
    }
    text = {name: {font_color: {solid: state["ink"]}} for name, state in by_state.items() if state["ink"]}
    fill = {
        name: {properties["fill_color"]: {solid: state["fill"]}, properties["transparency"]: 100 if state["plain"] else 0} for name, state in by_state.items()
    }
    lined = {
        name: {show: bool(state["outline"]), **({properties["line_color"]: {solid: state["outline"]}, properties["weight"]: 1} if state["outline"] else {})}
        for name, state in by_state.items()
    }
    return {
        **held,
        lettered: _stated(held.get(lettered), text),
        filled: _stated(held.get(filled), fill),
        outline: _stated(held.get(outline), lined),
    }


def _navigation_grid(slot: dict, samples: list[list[int]]) -> dict:
    axis = 1 if slot["height"] > slot["width"] else 0
    grid = {"orientation": int(config.get("navigator", "vertical" if axis else "horizontal"))}
    extent = min((box[axis + 2] - box[axis] for box in samples), default=0)
    if extent <= 0:
        return grid
    first, second = sorted(samples, key=lambda box: box[axis])[:2] if len(samples) > 1 else (samples[0], samples[0])
    between = second[axis] - first[axis + 2]
    gap = between if 0 < between < extent else 0
    cells = max(1, (slot["height" if axis else "width"] + gap) // (extent + gap))
    return {**grid, "rowCount" if axis else "columnCount": cells, "cellPadding": gap}


def _stated(entries: list | None, by_state: dict) -> list:
    pbir = _pbir()
    selector, properties_key, identity = pbir["objects"]["selector"], pbir["objects"]["properties"], pbir["selector"]["id"]
    held = [dict(entry) for entry in entries or []]
    for name, properties in by_state.items():
        own = next((entry for entry in held if entry.get(selector) == {identity: name}), None)
        if own is None:
            held.append({properties_key: properties, selector: {identity: name}})
        else:
            own[properties_key] = {**own.get(properties_key, {}), **properties}
    return held
