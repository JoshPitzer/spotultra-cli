from ..... import config
from .....core.report import headers, pbir, slots
from .....core.report.template import text_runs as template_text_runs
from .....errors import ProjectError

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
RECORDS_DIR = "example"
RECORDS_FILE = "records.yaml"
TARGETS_FILE = "targets.yaml"
GROUP_KEYS = set(config.data(RECORDS_DIR, RECORDS_FILE)["header_design"].values())
SURFACE_KEYS = set(config.data(RECORDS_DIR, RECORDS_FILE)["header_surface"].values())
TEXT_KEYS = {config.data(RECORDS_DIR, RECORDS_FILE)["header_item"][name] for name in ("id", "kind", "box", "alignment", "typography", "content")}
IMAGE_KEYS = {config.data(RECORDS_DIR, RECORDS_FILE)["header_item"][name] for name in ("id", "kind", "box", "logo")}
IDENTIFIER = headers.IDENTIFIER


def records() -> dict:
    return config.data(RECORDS_DIR, RECORDS_FILE)


def messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["headers"]


def _design_messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["design"]


def layer_elements(entry: dict) -> list[dict]:
    keys = records()
    found = {}
    for region in entry.get(keys["target"]["elements"], []):
        for item in region[keys["element_group"]["items"]]:
            found.setdefault(tuple(item[keys["element"]["box"]]), item)
    return [found[box] for box in slots.reading_order(list(found))]


def as_box(value: object) -> tuple | None:
    if not isinstance(value, list) or len(value) != 4 or any(type(number) is not int for number in value):
        return None
    return tuple(value) if value[0] < value[2] and value[1] < value[3] else None


def _contains(outer: tuple, inner: tuple) -> bool:
    return outer[0] <= inner[0] < inner[2] <= outer[2] and outer[1] <= inner[1] < inner[3] <= outer[3]


def remaining(entry: dict) -> list[dict]:
    keys = records()
    header = next(spec for spec in config.data(RECORDS_DIR, TARGETS_FILE).values() if spec.get("design") == keys["designs"]["header"])
    names = entry.get(keys["target"]["names"], {})
    named = {as_box(names.get(key)) for key in header["names"]} if isinstance(names, dict) else set()
    return [item for item in layer_elements(entry) if tuple(item[keys["element"]["box"]]) not in named]


def _sample(value: object, parent: tuple, name: str) -> list | None:
    if value is None:
        return None
    box = as_box(value)
    if box is None or not _contains(parent, box):
        raise ProjectError(messages()["sample_box"].format(name=name, value=value, parent=list(parent)))
    return list(box)


def _surface(value: object, parent: tuple) -> dict:
    keys = records()["header_surface"]
    if not isinstance(value, dict) or set(value) != SURFACE_KEYS:
        raise ProjectError(messages()["surface"])
    radius = value[keys["radius"]]
    if type(radius) is not int or not 0 <= radius <= min(parent[2] - parent[0], parent[3] - parent[1]) // 2:
        raise ProjectError(messages()["radius"])
    texts = _design_messages()
    return {
        keys["radius"]: radius,
        **{
            keys[name]: _sample(value[keys[name]], parent, texts[shown])
            for name, shown in (("background", "surface_background_name"), ("border", "surface_border_name"))
        },
    }


def _content(value: object) -> dict:
    keys, texts = records()["header_content"], messages()
    if not isinstance(value, dict):
        raise ProjectError(texts["content"])
    if set(value) == {keys["text"]}:
        if not isinstance(value[keys["text"]], str) or not value[keys["text"]].strip():
            raise ProjectError(texts["literal"])
    elif set(value) == {keys["intent"], keys["binding"], keys["preview"]}:
        if any(not isinstance(value[key], str) or not value[key].strip() for key in (keys["intent"], keys["preview"])):
            raise ProjectError(texts["dynamic"])
        binding = value[keys["binding"]]
        if binding is not None and (not isinstance(binding, str) or not binding.strip()):
            raise ProjectError(texts["binding"])
    else:
        raise ProjectError(texts["content_keys"])
    return dict(value)


def _item(value: object, parent: tuple, used: set[str]) -> dict:
    keys, texts, vocab = records()["header_item"], messages(), pbir.names()
    kinds, style_keys, named = config.data(*headers.VALUES_PATH)["item_kinds"], vocab["text_style"], vocab["text_style_values"]
    if not isinstance(value, dict) or value.get(keys["kind"]) not in (kinds["text"], kinds["image"]):
        raise ProjectError(texts["kind"])
    found_keys = TEXT_KEYS if value[keys["kind"]] == kinds["text"] else IMAGE_KEYS
    if set(value) != found_keys:
        raise ProjectError(texts["child_keys"].format(kind=value[keys["kind"]], keys=config.listed(sorted(found_keys))))
    identity = value[keys["id"]]
    if not isinstance(identity, str) or not IDENTIFIER.fullmatch(identity) or identity.casefold() in used:
        raise ProjectError(texts["child_id"])
    used.add(identity.casefold())
    box = _sample(value[keys["box"]], parent, texts["child"])
    if box is None:
        raise ProjectError(texts["child_box"])
    found = {keys["id"]: identity, keys["kind"]: value[keys["kind"]], keys["box"]: box}
    if value[keys["kind"]] == kinds["image"]:
        if type(value[keys["logo"]]) is not bool:
            raise ProjectError(texts["logo"])
        return {**found, keys["logo"]: value[keys["logo"]]}
    if value[keys["alignment"]] not in vocab["alignment_values"].values():
        raise ProjectError(texts["alignment"])
    style = value[keys["typography"]]
    problems = template_text_runs.text_run_problems(style, require_typography=True)
    if problems:
        raise ProjectError(texts["typography"].format(problems=config.listed(problems)))
    if style_keys["color"] in style:
        raise ProjectError(texts["colour"])
    weights, decorations = (named["normal"], named["bold"]), (named["none"], named["underline"])
    if style[style_keys["font_weight"]] not in weights or style.get(style_keys["text_decoration"], named["none"]) not in decorations:
        raise ProjectError(texts["weight"])
    content = _content(value[keys["content"]])
    none = config.data(*headers.PBIR_VALUES_PATH)["text"]["transforms"]["none"]
    if records()["header_content"]["intent"] in content and (style["transform"] != none or style["character_spacing"]):
        raise ProjectError(texts["dynamic_style"])
    return {
        **found,
        keys["alignment"]: value[keys["alignment"]],
        keys["typography"]: {style_keys["font_style"]: named["normal"], style_keys["text_decoration"]: named["none"], **style},
        keys["content"]: content,
    }


def validate(entry: dict, given: object) -> list[dict]:
    keys, texts = records(), messages()
    group_keys = keys["header_design"]
    if entry.get(keys["target"]["status"]) != keys["statuses"]["captured"]:
        raise ProjectError(texts["not_captured"])
    boxes = [tuple(item[keys["element"]["box"]]) for item in remaining(entry)]
    if given is None and not boxes:
        return []
    if not isinstance(given, list):
        raise ProjectError(texts["not_list"])
    found, used = {}, set()
    for group in given:
        if not isinstance(group, dict) or set(group) != GROUP_KEYS:
            raise ProjectError(texts["group_keys"])
        box = as_box(group[group_keys["box"]])
        if box is None or box not in boxes or box in found:
            why = (
                _design_messages()["named_twice"]
                if box in found
                else _design_messages()["not_one_of"].format(boxes=config.listed(map(str, sorted(map(list, boxes)))))
            )
            raise ProjectError(texts["group_box"].format(box=group[group_keys["box"]], why=why))
        items = group[group_keys["items"]]
        if not isinstance(items, list) or not items:
            raise ProjectError(texts["no_items"])
        found[box] = {
            group_keys["box"]: list(box),
            group_keys["surface"]: _surface(group[group_keys["surface"]], box),
            group_keys["items"]: [_item(item, box, used) for item in items],
        }
    if set(found) != set(boxes):
        raise ProjectError(texts["coverage"])
    return [found[box] for box in boxes]


def suggest(entry: dict) -> dict:
    keys = records()
    choice, group_keys, surface_keys = keys["design_choice"], keys["header_design"], keys["header_surface"]
    measured = remaining(entry)
    return {
        choice["value"]: [
            {
                group_keys["box"]: list(item[keys["element"]["box"]]),
                group_keys["surface"]: {surface_keys["background"]: None, surface_keys["border"]: None, surface_keys["radius"]: 0},
                group_keys["items"]: [],
            }
            for item in measured
        ],
        choice["candidates"]: measured,
        choice["uncertainties"]: ["header_design"] if measured else [],
    }
