import re
from pathlib import Path

from ..... import config
from .....core.report.fields import field_list
from .....errors import ProjectError
from . import terms

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["library"]


def visual(library, entry: dict) -> None:
    definition = entry["definition"]
    if not isinstance(definition, dict):
        raise ProjectError(f"prebound visual {entry['id']} must hold a report visual definition")
    kind = terms.definition_kind(definition, library._vocabulary)
    vocabulary = library._vocabulary[kind]
    if entry.get("native") != vocabulary["visual"]:
        raise ProjectError(f"prebound visual {entry['id']} must retain its native visual identity")
    if "default" in entry and type(entry["default"]) is not bool:
        raise ProjectError(f"prebound visual {entry['id']} default is true or false")
    roles = vocabulary["roles"]
    if not any(name in definition for name in roles):
        raise ProjectError(f"prebound visual {entry['id']} has no field bindings")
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
    value = entry["definition"]
    definition = value if isinstance(value, dict) else {value: None}
    names = [name for name in definition if name not in ("with", "trend")]
    if len(names) != 1 or library._ref(names[0], entry["id"]).kind != "Measure":
        raise ProjectError(f"prebound figure {entry['id']} must bind a model measure")
    if definition.get("trend") and library._ref(definition["trend"], entry["id"]).kind != "Column":
        raise ProjectError(f"prebound figure {entry['id']} trend must bind a model column")
    for reference in field_list(definition.get("with") or []):
        if isinstance(reference, dict):
            names = [name for name in reference if name != "detail"]
            if len(names) != 1:
                raise ProjectError(f"prebound figure {entry['id']} has an invalid reference label")
            library._ref(names[0], entry["id"])
            if reference.get("detail"):
                library._ref(reference["detail"], entry["id"])
        else:
            library._ref(reference, entry["id"])


def slicer(library, entry: dict) -> None:
    if not isinstance(entry.get("definition"), str) or not isinstance(entry.get("mode"), str):
        raise ProjectError(f"prebound slicer {entry['id']} needs its fixed field and mode")
    match = re.fullmatch(r"(.*?\])\s+(\S+)(.*)", entry["definition"])
    if match is None or match.group(2) != entry["mode"]:
        raise ProjectError(f"prebound slicer {entry['id']} has an invalid fixed definition")
    ref = library._ref(match.group(1), entry["id"])
    if ref.kind != "Column" or entry.get("field_type") != terms.field_type(ref):
        raise ProjectError(f"prebound slicer {entry['id']} must retain its model column type")
    if not isinstance(entry.get("native"), str) or "native_mode" not in entry:
        raise ProjectError(f"prebound slicer {entry['id']} needs its native identity and mode")
    native = str(entry["native_mode"] or "").casefold()
    if native in ("between", "before", "after", "lessthan", "greaterthan") and entry["field_type"] == "text":
        raise ProjectError(f"prebound slicer {entry['id']} range requires a numeric or date binding")
    if native in ("relative", "relativetime", "relativedatepicker") and entry["field_type"] != "date":
        raise ProjectError(f"prebound slicer {entry['id']} relative mode requires a date binding")


def component(library, entry: dict) -> None:
    definition = entry["definition"]
    if not isinstance(entry.get("native"), str) or not isinstance(definition, dict) or definition.get("visualType") != entry["native"]:
        raise ProjectError(f"prebound component {entry['id']} must retain its declared native visual type")
    bindings = entry.get("bindings")
    if not isinstance(bindings, dict):
        raise ProjectError(f"prebound component {entry['id']} needs explicit fixed bindings")
    query = definition.get("query") or {}
    state = query.get("queryState") if isinstance(query, dict) else None
    state = state if state is not None else {}
    if not isinstance(state, dict):
        raise ProjectError(f"prebound component {entry['id']} queryState must be a mapping")
    for role, values in bindings.items():
        expected = [library._ref(value, entry["id"]).field() for value in field_list(values)]
        projections = state.get(role, {}).get("projections", []) if isinstance(state.get(role), dict) else []
        actual = [item.get("field") for item in projections if isinstance(item, dict)] if isinstance(projections, list) else []
        if actual != expected:
            raise ProjectError(f"prebound component {entry['id']} encoded {role} fields do not match its declared model bindings")
    for role, value in state.items():
        if not isinstance(value, dict) or not isinstance(value.get("projections"), list):
            raise ProjectError(f"prebound component {entry['id']} has invalid {role} projections")
        if any(not isinstance(item, dict) or "field" not in item for item in value["projections"]):
            raise ProjectError(f"prebound component {entry['id']} has invalid {role} fields")
        if value["projections"] and role not in bindings:
            raise ProjectError(f"prebound component {entry['id']} has undeclared {role} model bindings")
    resources(library, definition, entry["id"])


def resources(library, value, identity: str) -> None:
    if isinstance(value, dict):
        if "ResourcePackageItem" in value:
            resource = value["ResourcePackageItem"]
            if not isinstance(resource, dict) or resource.get("ItemName") not in (library._data.get("assets") or {}):
                raise ProjectError(f"prebound component {identity} refers to an undeclared catalog resource")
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
            raise ProjectError(f"the prebound catalog requires one default for {native}")


def composites(library) -> list:
    defaults = library._data.get("report_defaults") or {}
    if not isinstance(defaults, dict):
        raise ProjectError("prebound catalog report_defaults must be a mapping")
    for name in ("banner", "headline"):
        if name in defaults and (not isinstance(defaults[name], str) or library._ref(defaults[name], name).kind != "Measure"):
            raise ProjectError(f"prebound catalog {name} must name a shared model measure")
    found = defaults.get("composite_figures", [])
    if not isinstance(found, list):
        raise ProjectError("composite_figures must be a list of prebound figure definitions")
    for entry in found:
        if not isinstance(entry, dict) or set(entry) != {"primary", "comparison", "status", "commentary", "progress"}:
            raise ProjectError("composite figures require primary, comparison, status, commentary and progress bindings")
        progress = entry["progress"]
        if not isinstance(progress, dict) or set(progress) != {"value", "remaining"}:
            raise ProjectError("composite figure progress must contain value and remaining measures")
        for name in [entry[key] for key in ("primary", "comparison", "status", "commentary")] + list(progress.values()):
            if not isinstance(name, str) or library._ref(name, "composite figure").kind != "Measure":
                raise ProjectError("composite figures must bind shared model measures")
    return found


def assets(data: dict, directory: Path) -> dict:
    found = {}
    declared = data.get("assets") or {}
    if not isinstance(declared, dict):
        raise ProjectError("prebound catalog assets must be a mapping")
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
            raise ProjectError("prebound catalog assets need safe names and relative file paths")
        source = (directory / entry["file"]).resolve()
        if not source.is_relative_to(directory) or entry.get("type") not in ("Image", "ShapeMap"):
            raise ProjectError("prebound catalog assets must stay inside the catalog preview folder and declare Image or ShapeMap type")
        try:
            found[name] = source.read_bytes()
        except OSError as error:
            raise ProjectError(f"prebound catalog asset {name}: {error}; catalog init installs it") from None
    return found
