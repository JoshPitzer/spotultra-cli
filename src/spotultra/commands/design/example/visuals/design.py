from copy import deepcopy

from ..... import config, datafiles
from .....core.report import authoring as native_authoring
from .....core.report import pbir, slots
from .....core.report.layout import bounds
from .....core.report.template import options as template_options
from .....errors import ProjectError, SpecError
from .. import measurements
from . import content, samples

CHOICE_KEYS = {
    config.data(*datafiles.EXAMPLE_RECORDS)["visual_panel"][name]
    for name in ("box", "kind", "visual", "palette", "surface", "title", "subtitle", "chart", "grid")
}


def _design_messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["example"]["design"]


def authoring_definition(visual: str, registry: dict | None, authoring: dict | None) -> dict:
    native = (registry or {}).get(visual, {}).get("visual")
    definition = (authoring or {}).get(native)
    if not isinstance(definition, dict):
        raise ProjectError(samples.messages()["authoring"])
    return definition


def named_appearance(chosen: dict, registry: dict | None, authoring: dict | None) -> dict:
    texts, choice = samples.messages(), samples.records()["visual_panel"]
    values = chosen.get(choice["appearance"], {})
    if not isinstance(values, dict):
        raise ProjectError(texts["appearance"])
    if not values:
        return {"objects": {}, "container": {}}
    try:
        return native_authoring.materialize(authoring_definition(chosen[choice["visual"]], registry, authoring), values, context=chosen)
    except SpecError as error:
        raise ProjectError(texts["error"].format(error=error)) from None


def validate(entry: dict, given: object, registry: dict | None = None, authoring: dict | None = None) -> list[dict]:
    keys, texts, design_texts, vocab = samples.records(), samples.messages(), _design_messages(), pbir.names()
    choice, kinds = keys["visual_panel"], config.data(*datafiles.REPORT_SLOTS)["visual_kinds"]
    objects, label_position = vocab["objects"], vocab["properties"]["label_position"]
    chart_keys, marks_keys, grid_keys, column_keys, role, gap_keys = (
        keys["visual_chart"],
        keys["visual_marks"],
        keys["visual_grid"],
        keys["visual_column"],
        keys["visual_role"],
        keys["unrepresented"],
    )
    if entry.get(keys["target"]["status"]) != keys["statuses"]["captured"]:
        raise ProjectError(texts["not_captured"])
    if not isinstance(given, list):
        raise ProjectError(texts["not_list"])
    boxes = [tuple(item[keys["element"]["box"]]) for item in measurements.layer_elements(entry)]
    found = {}
    optional = {choice["appearance"], choice["preview_component"], choice["unrepresented"]}
    for item in given:
        box, kind, visual, palette = _checked(item, optional, boxes, found, choice, kinds, registry, texts, design_texts)
        found[box] = {
            choice["box"]: list(box),
            choice["kind"]: kind,
            choice["visual"]: visual,
            choice["palette"]: palette,
            choice["surface"]: samples.panel_surface(item[choice["surface"]], box, entry.get(keys["target"]["size"])),
            **{
                choice[name]: samples.text_role(item[choice[name]], box, texts[shown]) if item[choice[name]] is not None else None
                for name, shown in (("title", "title_name"), ("subtitle", "subtitle_name"))
            },
            choice["chart"]: content.chart_appearance(item[choice["chart"]], box) if kind == kinds["chart"] else None,
            choice["grid"]: content.grid_appearance(item[choice["grid"]], box) if kind == kinds["grid"] else None,
        }
        _optional_entries(item, choice, gap_keys, texts, found, box, visual, registry, authoring)
        _check_effects(registry, found, box, choice, visual, chart_keys, marks_keys, grid_keys, column_keys, objects, label_position, role, design_texts)
    if set(found) != set(boxes):
        raise ProjectError(texts["coverage"])
    return [found[box] for box in boxes]


def _checked(item, optional, boxes, found, choice, kinds, registry, texts, design_texts) -> tuple:
    if not isinstance(item, dict) or not set(item) >= CHOICE_KEYS or set(item) - CHOICE_KEYS - optional:
        raise ProjectError(texts["choice_keys"].format(keys=config.listed(sorted(CHOICE_KEYS))))
    box = bounds(item[choice["box"]])
    if box is None or box not in boxes or box in found:
        why = design_texts["named_twice"] if box in found else design_texts["not_one_of"].format(boxes=config.listed(map(str, sorted(map(list, boxes)))))
        raise ProjectError(texts["panel_box"].format(box=item[choice["box"]], why=why))
    kind = item[choice["kind"]]
    if kind not in kinds.values():
        raise ProjectError(texts["kind"])
    visual = item[choice["visual"]]
    if not isinstance(visual, str) or not visual.strip():
        raise ProjectError(texts["visual_name"])
    if registry is not None and (visual not in registry or registry[visual].get("style") != kind):
        raise ProjectError(texts["family"].format(visual=visual, kind=kind))
    if not isinstance(item[choice["palette"]], list):
        raise ProjectError(texts["palette"])
    palette = [samples.sampled(sample, box, texts["palette_name"]) for sample in item[choice["palette"]]]
    if any(sample is None for sample in palette):
        raise ProjectError(texts["palette_sample"])
    if kind == kinds["grid"] and palette:
        raise ProjectError(texts["grid_palette"])
    for other in ("chart", "grid"):
        if kinds[other] != kind and item[choice[other]] is not None:
            raise ProjectError(texts["null_other"].format(kind=kind, other=choice[other]))
    return box, kind, visual, palette


def _optional_entries(item, choice, gap_keys, texts, found, box, visual, registry, authoring) -> None:
    if choice["preview_component"] in item:
        pin = item[choice["preview_component"]]
        if (
            not isinstance(pin, str)
            or not pin.strip()
            or (registry is not None and (pin not in registry or registry[pin]["visual"] != registry[visual]["visual"]))
        ):
            raise ProjectError(texts["preview_component"])
        found[box][choice["preview_component"]] = pin
    if choice["unrepresented"] in item:
        problems = slots.appearance_gaps(item[choice["unrepresented"]], config.data(*datafiles.HELP_COMMANDS_EXAMPLE)["options"]["design"])
        if problems:
            raise ProjectError(config.listed(problems))
        found[box][choice["unrepresented"]] = [
            {
                gap_keys["feature"]: gap[gap_keys["feature"]].strip(),
                gap_keys["box"]: samples.sampled(gap[gap_keys["box"]], box, texts["unrepresented_name"]),
            }
            for gap in item[choice["unrepresented"]]
        ]
    if choice["appearance"] in item:
        found[box][choice["appearance"]] = deepcopy(item[choice["appearance"]])
        named_appearance(found[box], registry, authoring)
        if not found[box][choice["appearance"]]:
            found[box].pop(choice["appearance"])


def _check_effects(registry, found, box, choice, visual, chart_keys, marks_keys, grid_keys, column_keys, objects, label_position, role, design_texts) -> None:
    if registry is not None:
        chosen = found[box]
        chart, grid = chosen[choice["chart"]], chosen[choice["grid"]]
        effects = {
            "visual": visual,
            "gradient": chart[chart_keys["marks"]][marks_keys["gradient"]] if chart else False,
            "heatmap": grid[grid_keys["heatmap"]] if grid else False,
            "databars": [column for column in grid[grid_keys["columns"]] if column[column_keys["databars"]] is not None] if grid else [],
            "objects": (
                {objects["labels"]: [{objects["properties"]: {label_position: chart[chart_keys["labels"]][role["position"]]}}]}
                if chart and chart[chart_keys["labels"]]
                else {}
            ),
        }
        problems = template_options.visual_effect_problems(effects, registry)
        if problems:
            raise ProjectError(design_texts["problems"].format(problems=config.listed(problems)))


def suggest(entry: dict, registry: dict | None = None) -> dict:
    keys = samples.records()
    choice, suggested, kinds = keys["visual_panel"], keys["design_choice"], keys["visual_kind"]
    measured = measurements.layer_elements(entry)
    return {
        suggested["value"]: [
            {
                choice["box"]: list(item[keys["element"]["box"]]),
                **dict.fromkeys(choice[name] for name in ("kind", "visual", "palette", "surface", "title", "subtitle", "chart", "grid")),
                choice["appearance"]: {},
            }
            for item in measured
        ],
        suggested["candidates"]: measured,
        suggested["uncertainties"]: ["visual_design"],
        **(
            {
                keys["result"]["visual_kinds"]: {
                    name: {kinds["family"]: item["style"], kinds["native"]: item["visual"], kinds["options"]: sorted(template_options.visual_options(item))}
                    for name, item in registry.items()
                }
            }
            if registry is not None
            else {}
        ),
    }


def observations(definition: dict, guidance: list[dict]) -> list[dict]:
    shown = samples.records()["visual_observation"]
    result = []
    for observation in guidance:
        if observation.get("requires_slot") and observation["requires_slot"] not in definition.get("slots", {}):
            continue
        controls = {}
        for name, keys in observation["controls"].items():
            slot = definition.get("slots", {}).get(name, {})
            properties = slot.get("properties", {})
            allowed = slot.get("native_properties", properties)
            selected = {key: properties[key]["type"] for key in keys if key in properties and key in allowed}
            if selected:
                controls[name] = selected
        if controls:
            result.append({shown["observe"]: observation["observe"], shown["appearance_controls"]: controls})
    return result
