import re
from copy import deepcopy

from ..... import config
from .....core.report import pbir
from .....core.report.fields import field_list
from .....errors import ProjectError
from . import terms
from .catalog import Catalog

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["library"]


def normalized_style(catalog: Catalog, style: dict, definition: dict, registry: dict | None = None) -> dict:
    result = deepcopy(style)
    registry = registry or catalog._registry
    kind = terms.definition_kind(definition, registry)
    native = registry[kind]["visual"]
    pin = style.get("preview_component")
    selected = next(
        (entry for entry in catalog._visuals if entry["native"] == native and (not pin or entry["id"] == pin) and catalog._adapt(entry, kind) == definition),
        None,
    )
    if selected is None:
        raise ProjectError(_messages()["not_prebound"])
    for section in ("objects", "container"):
        merged = deepcopy(selected.get(section) or {})
        for key, entries in result.get(section, {}).items():
            pbir.merge_entries(merged, key, deepcopy(entries))
        result[section] = merged
    bars = result.get("databars") or []
    if not bars:
        return result
    values = next((field_list(definition[name]) for name, role in registry[kind]["roles"].items() if role == "Values" and name in definition), [])
    texts = _messages()
    numeric = [index for index, value in enumerate(values) if catalog._ref(value, texts["selected_component"]).type in terms.NUMERIC]
    if not numeric:
        raise ProjectError(texts["no_numeric"])
    used, remapped = set(), []
    for item in bars:
        target = item["index"] if item["index"] in numeric and item["index"] not in used else next((index for index in numeric if index not in used), None)
        if target is None:
            break
        item["index"] = target
        used.add(target)
        remapped.append(item)
    result["databars"] = remapped
    return result


def normalized_slicer(catalog: Catalog, style: dict, definition: str, modes: dict) -> dict:
    result = deepcopy(style)
    match = re.match(r"^(.*?\])", definition)
    if match is None:
        raise ProjectError(_messages()["no_slicer_field"])
    result["field_type"] = terms.field_type(catalog._ref(match.group(1), _messages()["selected_slicer"]))
    return result
