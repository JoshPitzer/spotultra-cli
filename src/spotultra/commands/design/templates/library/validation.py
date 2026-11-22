import re
from pathlib import Path

from ..... import config
from .....core.report.fields import field_list
from .....errors import ProjectError
from . import terms

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
FORMATS_DIR = "formats"
PBIR_FILE = "pbir.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["library"]


def _pbir() -> dict:
    return config.data(FORMATS_DIR, PBIR_FILE)


def visual(library, entry: dict) -> None:
    texts = _messages()
    definition = entry["definition"]
    if not isinstance(definition, dict):
        raise ProjectError(texts["visual_definition"].format(identity=entry["id"]))
    kind = terms.definition_kind(definition, library._vocabulary)
    vocabulary = library._vocabulary[kind]
    if entry.get("native") != vocabulary["visual"]:
        raise ProjectError(texts["visual_native"].format(identity=entry["id"]))
    if "default" in entry and type(entry["default"]) is not bool:
        raise ProjectError(texts["visual_default"].format(identity=entry["id"]))
    roles = vocabulary["roles"]
    if not any(name in definition for name in roles):
        raise ProjectError(texts["visual_unbound"].format(identity=entry["id"]))
    for name in roles:
        if name in definition:
            for value in field_list(definition[name]):
                library._ref(value, entry["id"])
    for key in ("reference",):
        if key in definition:
            library._ref(definition[key], entry["id"])
    if definition.get("sort"):
        library._ref(re.sub(r"\s+(?:asc|desc)$", "", definition["sort"], flags=re.I), entry["id"])
    for name, native in roles.items():
        if native == "Values" and name in definition:
            library._numeric[entry["id"]] = tuple(
                index for index, value in enumerate(field_list(definition[name])) if library._ref(value, entry["id"]).type in terms.NUMERIC
            )
    library._numeric.setdefault(entry["id"], ())


def figure(library, entry: dict) -> None:
    texts, kinds = _messages(), _pbir()["query"]
    value = entry["definition"]
    definition = value if isinstance(value, dict) else {value: None}
    names = [name for name in definition if name not in ("with", "trend")]
    if len(names) != 1 or library._ref(names[0], entry["id"]).kind != kinds["measure"]:
        raise ProjectError(texts["figure_measure"].format(identity=entry["id"]))
    if definition.get("trend") and library._ref(definition["trend"], entry["id"]).kind != kinds["column"]:
        raise ProjectError(texts["figure_trend"].format(identity=entry["id"]))
    for reference in field_list(definition.get("with") or []):
        if isinstance(reference, dict):
            names = [name for name in reference if name != "detail"]
            if len(names) != 1:
                raise ProjectError(texts["figure_label"].format(identity=entry["id"]))
            library._ref(names[0], entry["id"])
            if reference.get("detail"):
                library._ref(reference["detail"], entry["id"])
        else:
            library._ref(reference, entry["id"])


def slicer(library, entry: dict) -> None:
    texts = _messages()
    if not isinstance(entry.get("definition"), str) or not isinstance(entry.get("mode"), str):
        raise ProjectError(texts["slicer_fixed"].format(identity=entry["id"]))
    match = re.fullmatch(r"(.*?\])\s+(\S+)(.*)", entry["definition"])
    if match is None or match.group(2) != entry["mode"]:
        raise ProjectError(texts["slicer_definition"].format(identity=entry["id"]))
    ref = library._ref(match.group(1), entry["id"])
    if ref.kind != _pbir()["query"]["column"] or entry.get("field_type") != terms.field_type(ref):
        raise ProjectError(texts["slicer_type"].format(identity=entry["id"]))
    if not isinstance(entry.get("native"), str) or "native_mode" not in entry:
        raise ProjectError(texts["slicer_native"].format(identity=entry["id"]))
    native = str(entry["native_mode"] or "").casefold()
    if native in ("between", "before", "after", "lessthan", "greaterthan") and entry["field_type"] == "text":
        raise ProjectError(texts["slicer_range"].format(identity=entry["id"]))
    if native in ("relative", "relativetime", "relativedatepicker") and entry["field_type"] != "date":
        raise ProjectError(texts["slicer_relative"].format(identity=entry["id"]))


def component(library, entry: dict) -> None:
    texts, pbir = _messages(), _pbir()
    visual_keys, query_keys, field = pbir["visual_config"], pbir["visual_query"], pbir["projection"]["field"]
    projections_key = query_keys["projections"]
    definition = entry["definition"]
    if not isinstance(entry.get("native"), str) or not isinstance(definition, dict) or definition.get(visual_keys["visual_type"]) != entry["native"]:
        raise ProjectError(texts["component_type"].format(identity=entry["id"]))
    bindings = entry.get("bindings")
    if not isinstance(bindings, dict):
        raise ProjectError(texts["component_bindings"].format(identity=entry["id"]))
    query = definition.get(visual_keys["query"]) or {}
    state = query.get(query_keys["query_state"]) if isinstance(query, dict) else None
    state = state if state is not None else {}
    if not isinstance(state, dict):
        raise ProjectError(texts["component_state"].format(identity=entry["id"]))
    for role, values in bindings.items():
        expected = [library._ref(value, entry["id"]).field() for value in field_list(values)]
        projections = state.get(role, {}).get(projections_key, []) if isinstance(state.get(role), dict) else []
        actual = [item.get(field) for item in projections if isinstance(item, dict)] if isinstance(projections, list) else []
        if actual != expected:
            raise ProjectError(texts["component_fields"].format(identity=entry["id"], role=role))
    for role, value in state.items():
        if not isinstance(value, dict) or not isinstance(value.get(projections_key), list):
            raise ProjectError(texts["component_projections"].format(identity=entry["id"], role=role))
        if any(not isinstance(item, dict) or field not in item for item in value[projections_key]):
            raise ProjectError(texts["component_field"].format(identity=entry["id"], role=role))
        if value[projections_key] and role not in bindings:
            raise ProjectError(texts["component_undeclared"].format(identity=entry["id"], role=role))
    resources(library, definition, entry["id"])


def resources(library, value, identity: str) -> None:
    if isinstance(value, dict):
        keys = _pbir()["query"]
        if keys["resource"] in value:
            resource = value[keys["resource"]]
            if not isinstance(resource, dict) or resource.get(keys["item_name"]) not in (library._data.get("assets") or {}):
                raise ProjectError(_messages()["component_resource"].format(identity=identity))
        for child in value.values():
            resources(library, child, identity)
    elif isinstance(value, list):
        for child in value:
            resources(library, child, identity)


def completeness(library) -> None:
    required = {entry["visual"] for entry in library._registry.values()}
    missing = required - {entry["native"] for entry in library._visuals}
    if missing:
        raise ProjectError(_messages()["visuals_incomplete"].format(natives=config.listed(sorted(missing))))
    missing_modes = {terms.mode_identity(value) for value in library._modes.values()} - {library._slicer_identity(entry) for entry in library._slicers}
    if missing_modes:
        raise ProjectError(_messages()["slicers_incomplete"].format(modes=config.listed(str(value) for value in sorted(missing_modes, key=str))))
    for native in required:
        defaults = [entry for entry in library._visuals if entry["native"] == native and entry.get("default")]
        if len(defaults) != 1:
            raise ProjectError(_messages()["one_default"].format(native=native))


def composites(library) -> list:
    texts, measure = _messages(), _pbir()["query"]["measure"]
    defaults = library._data.get("report_defaults") or {}
    if not isinstance(defaults, dict):
        raise ProjectError(texts["defaults_mapping"])
    for name in ("banner", "headline"):
        if name in defaults and (not isinstance(defaults[name], str) or library._ref(defaults[name], name).kind != measure):
            raise ProjectError(texts["default_measure"].format(name=name))
    found = defaults.get("composite_figures", [])
    if not isinstance(found, list):
        raise ProjectError(texts["composite_list"])
    for entry in found:
        if not isinstance(entry, dict) or set(entry) != {"primary", "comparison", "status", "commentary", "progress"}:
            raise ProjectError(texts["composite"])
        progress = entry["progress"]
        if not isinstance(progress, dict) or set(progress) != {"value", "remaining"}:
            raise ProjectError(texts["composite_progress"])
        for name in [entry[key] for key in ("primary", "comparison", "status", "commentary")] + list(progress.values()):
            if not isinstance(name, str) or library._ref(name, texts["composite_figure"]).kind != measure:
                raise ProjectError(texts["composite_measures"])
    return found


def assets(data: dict, directory: Path) -> dict:
    texts, types = _messages(), _pbir()["resources"]["asset_types"]
    found = {}
    declared = data.get("assets") or {}
    if not isinstance(declared, dict):
        raise ProjectError(texts["assets_mapping"])
    for name, entry in declared.items():
        if (
            not isinstance(name, str)
            or not name
            or Path(name).name != name
            or "\\" in name
            or name in (".", "..")
            or not isinstance(entry, dict)
            or not isinstance(entry.get("file"), str)
        ):
            raise ProjectError(texts["asset_names"])
        source = (directory / entry["file"]).resolve()
        if not source.is_relative_to(directory) or entry.get("type") not in (types["image"], types["shape_map"]):
            raise ProjectError(texts["asset_place"])
        try:
            found[name] = source.read_bytes()
        except OSError as error:
            raise ProjectError(texts["asset_unreadable"].format(name=name, error=error)) from None
    return found
