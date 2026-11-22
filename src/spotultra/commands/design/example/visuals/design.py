from copy import deepcopy

from ..... import config
from .....core.report import authoring as native_authoring
from .....core.report import slots
from .....core.report.template import options as template_options
from .....errors import ProjectError, SpecError
from . import content, samples

CHOICE_KEYS = {"box", "kind", "visual", "palette", "surface", "title", "subtitle", "chart", "grid"}
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"


def _records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["visuals"]


def _design_messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["design"]


def authoring_definition(visual: str, registry: dict | None, authoring: dict | None) -> dict:
    native = (registry or {}).get(visual, {}).get("visual")
    definition = (authoring or {}).get(native)
    if not isinstance(definition, dict):
        raise ProjectError("--design: named appearance requires the selected visual's installed YAML authoring definition")
    return definition


def named_appearance(chosen: dict, registry: dict | None, authoring: dict | None) -> dict:
    values = chosen.get("appearance", {})
    if not isinstance(values, dict):
        raise ProjectError("--design: visual appearance maps named slot ids to control values")
    if not values:
        return {"objects": {}, "container": {}}
    try:
        return native_authoring.materialize(authoring_definition(chosen["visual"], registry, authoring), values, context=chosen)
    except SpecError as error:
        raise ProjectError(f"--design: {error}") from None


def validate(entry: dict, given: object, registry: dict | None = None, authoring: dict | None = None) -> list[dict]:
    if entry.get("status") != "captured":
        raise ProjectError("--design requires a captured chart-area layer; set its regions and elements first")
    if not isinstance(given, list):
        raise ProjectError("--design for chart-area is a list of complete per-panel designs")
    boxes = [tuple(item["box"]) for item in samples.panels(entry)]
    found = {}
    for item in given:
        if not isinstance(item, dict) or not set(item) >= CHOICE_KEYS or set(item) - CHOICE_KEYS - {"appearance", "preview_component", "unrepresented"}:
            raise ProjectError(_messages()["choice_keys"].format(keys=config.listed(sorted(CHOICE_KEYS))))
        box = samples.boxed(item["box"])
        if box is None or box not in boxes or box in found:
            why = (
                _design_messages()["named_twice"]
                if box in found
                else _design_messages()["not_one_of"].format(boxes=config.listed(map(str, sorted(map(list, boxes)))))
            )
            raise ProjectError(_messages()["panel_box"].format(box=item[_records()["element"]["box"]], why=why))
        kind = item["kind"]
        if kind not in ("chart", "grid", "plain"):
            raise ProjectError(_messages()["kind"])
        visual = item["visual"]
        if not isinstance(visual, str) or not visual.strip():
            raise ProjectError("--design: visual names an exact kind from visual_kinds")
        if registry is not None and (visual not in registry or registry[visual].get("style") != kind):
            raise ProjectError(f"--design: visual {visual!r} must name a catalog visual kind in the {kind} family")
        if not isinstance(item["palette"], list):
            raise ProjectError("--design: panel palette is an ordered list of source sample boxes; [] deliberately retains the global palette")
        palette = [samples.sampled(sample, box, "palette") for sample in item["palette"]]
        if any(sample is None for sample in palette):
            raise ProjectError("--design: every panel palette entry requires a source sample box")
        if kind == "grid" and palette:
            raise ProjectError("--design: grids record conditional-formatting colors on their columns, and palette is []")
        for other in ("chart", "grid"):
            if other != kind and item[other] is not None:
                raise ProjectError(f"--design: a {kind} panel states {other} as null")
        found[box] = {
            "box": list(box),
            "kind": kind,
            "visual": visual,
            "palette": palette,
            "surface": samples.panel_surface(item["surface"], box, entry.get("size")),
            **{key: samples.text_role(item[key], box, key) if item[key] is not None else None for key in ("title", "subtitle")},
            "chart": content.chart_appearance(item["chart"], box) if kind == "chart" else None,
            "grid": content.grid_appearance(item["grid"], box) if kind == "grid" else None,
        }
        if "preview_component" in item:
            pin = item["preview_component"]
            if (
                not isinstance(pin, str)
                or not pin.strip()
                or (registry is not None and (pin not in registry or registry[pin]["visual"] != registry[visual]["visual"]))
            ):
                raise ProjectError("--design: preview_component must name a catalog component for the selected native visual")
            found[box]["preview_component"] = pin
        if "unrepresented" in item:
            problems = slots.appearance_gaps(item["unrepresented"], "--design")
            if problems:
                raise ProjectError(config.listed(problems))
            found[box]["unrepresented"] = [
                {"feature": gap["feature"].strip(), "box": samples.sampled(gap["box"], box, "unrepresented feature")} for gap in item["unrepresented"]
            ]
        if "appearance" in item:
            found[box]["appearance"] = deepcopy(item["appearance"])
            named_appearance(found[box], registry, authoring)
            if not found[box]["appearance"]:
                found[box].pop("appearance")
        if registry is not None:
            chosen = found[box]
            chart, grid = chosen["chart"], chosen["grid"]
            effects = {
                "visual": visual,
                "gradient": chart["marks"]["gradient"] if chart else False,
                "heatmap": grid["heatmap"] if grid else False,
                "databars": [column for column in grid["columns"] if column["databars"] is not None] if grid else [],
                "objects": {"labels": [{"properties": {"labelPosition": chart["labels"]["position"]}}]} if chart and chart["labels"] else {},
            }
            problems = template_options.visual_effect_problems(effects, registry)
            if problems:
                raise ProjectError(_design_messages()["problems"].format(problems=config.listed(problems)))
    if set(found) != set(boxes):
        raise ProjectError("--design: state every current visual panel exactly once")
    return [found[box] for box in boxes]


def suggest(entry: dict, registry: dict | None = None) -> dict:
    measured = samples.panels(entry)
    return {
        "value": [
            {"box": list(item["box"]), **dict.fromkeys(("kind", "visual", "palette", "surface", "title", "subtitle", "chart", "grid")), "appearance": {}}
            for item in measured
        ],
        "candidates": measured,
        "uncertainties": ["visual_design"],
        **(
            {
                "visual_kinds": {
                    name: {"family": item["style"], "native": item["visual"], "options": sorted(template_options.visual_options(item))}
                    for name, item in registry.items()
                }
            }
            if registry is not None
            else {}
        ),
    }


def observations(definition: dict, guidance: list[dict]) -> list[dict]:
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
            result.append({"observe": observation["observe"], "appearance_controls": controls})
    return result
