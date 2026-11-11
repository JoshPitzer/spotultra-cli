import re
from copy import deepcopy
from pathlib import Path

from ..core import catalog as catalog_storage
from ..core import visual_vocabulary
from ..core.report import palette, pbir, slots
from ..core.report.fields import Fields, field_list
from ..errors import ProjectError, SpecError

NUMERIC = ("int64", "double", "decimal")
CATALOG_FILE = visual_vocabulary.CATALOG_FILE


def _mode_identity(value) -> tuple[str, str | None]:
    if isinstance(value, dict) and value.get("visual"):
        return value["visual"], None
    native = value.get("mode") if isinstance(value, dict) else value
    return "slicer", str(native).casefold() if native else None


def _field_type(ref) -> str:
    return "date" if ref.type == "dateTime" else "number" if ref.type in NUMERIC else "text"


def _definition_kind(definition: dict, vocabulary: dict) -> str:
    names = [name for name in definition if name in vocabulary]
    if len(names) != 1:
        raise ProjectError("a prebound visual definition must name exactly one catalog visual kind")
    return names[0]


class Catalog:
    def __init__(self, data: dict, model, registry: dict, modes: dict):
        if not isinstance(data, dict) or data.get("model") != "model.yaml":
            raise ProjectError("the prebound visual catalog must name the shared model.yaml")
        self._data = deepcopy(data)
        self._model_name = model.name
        self._fields = Fields(model)
        self._authoring = {}
        self._bindings = {}
        self._ready = False
        self._modes = deepcopy({**(self._data.get("modes") or {}), **modes})
        self._assets = {}
        self._visuals = self._records("visuals")
        self._registry = visual_vocabulary.registry(self._data, registry)
        self._vocabulary = self._data["vocabulary"]
        self._figures = self._records("figures")
        self._slicers = self._records("slicers")
        self._components = self._records("components") if self._data.get("components") else []
        self._numeric = {}
        for entry in self._visuals:
            self._validate_visual(entry)
        for entry in self._figures:
            self._validate_figure(entry)
        for entry in self._slicers:
            self._validate_slicer(entry)
        for entry in self._components:
            self._validate_component(entry)
        required = {entry["visual"] for entry in self._registry.values()}
        missing = required - {entry["native"] for entry in self._visuals}
        if missing:
            raise ProjectError("the prebound visual catalog is incomplete: " + ", ".join(sorted(missing)))
        missing_modes = {_mode_identity(value) for value in self._modes.values()} - {self._slicer_identity(entry) for entry in self._slicers}
        if missing_modes:
            raise ProjectError("the prebound slicer catalog is incomplete: " + ", ".join(str(value) for value in sorted(missing_modes, key=str)))
        for native in required:
            defaults = [entry for entry in self._visuals if entry["native"] == native and entry.get("default")]
            if len(defaults) != 1:
                raise ProjectError(f"the prebound catalog requires one default for {native}")
        defaults = self._data.get("report_defaults") or {}
        if not isinstance(defaults, dict):
            raise ProjectError("prebound catalog report_defaults must be a mapping")
        for name in ("banner", "headline"):
            if name in defaults and (not isinstance(defaults[name], str) or self._ref(defaults[name], name).kind != "Measure"):
                raise ProjectError(f"prebound catalog {name} must name a shared model measure")
        self._composites = defaults.get("composite_figures", [])
        if not isinstance(self._composites, list):
            raise ProjectError("composite_figures must be a list of prebound figure definitions")
        for entry in self._composites:
            if not isinstance(entry, dict) or set(entry) != {"primary", "comparison", "status", "commentary", "progress"}:
                raise ProjectError("composite figures require primary, comparison, status, commentary and progress bindings")
            progress = entry["progress"]
            if not isinstance(progress, dict) or set(progress) != {"value", "remaining"}:
                raise ProjectError("composite figure progress must contain value and remaining measures")
            for name in [entry[key] for key in ("primary", "comparison", "status", "commentary")] + list(progress.values()):
                if not isinstance(name, str) or self._ref(name, "composite figure").kind != "Measure":
                    raise ProjectError("composite figures must bind shared model measures")
        self._ready = True

    @classmethod
    def read(cls, path: Path, model, registry: dict, modes: dict):
        path = Path(path)
        data = visual_vocabulary.definitions(path)
        result = cls(data, model, registry, modes)
        result._authoring = catalog_storage.read_visual_authoring(path.parent.parent)
        for entry in result._authoring.values():
            palette.validate(entry["palette"])
        native_types = {entry["native"] for section in (result._visuals, result._slicers, result._components) for entry in section}
        native_types.add("cardVisual")
        missing = native_types - set(result._authoring)
        if missing:
            raise ProjectError("the visual authoring definitions are incomplete: " + ", ".join(sorted(missing)))
        directory = path.parent.resolve()
        assets = data.get("assets") or {}
        if not isinstance(assets, dict):
            raise ProjectError("prebound catalog assets must be a mapping")
        for name, entry in assets.items():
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
                result._assets[name] = source.read_bytes()
            except OSError as error:
                raise ProjectError(f"prebound catalog asset {name}: {error}; catalog init installs it") from None
        return result

    @property
    def visual_authoring(self) -> dict:
        return deepcopy(self._authoring)

    @property
    def vocabulary(self) -> dict:
        return deepcopy(self._vocabulary)

    @property
    def model_rules(self) -> dict:
        return deepcopy(self._data.get("model_rules") or {})

    @property
    def report_defaults(self) -> dict:
        return deepcopy(self._data.get("report_defaults") or {})

    @property
    def render_defaults(self) -> dict:
        result = {}
        for kind, vocabulary in self._registry.items():
            candidates = [entry for entry in self._visuals if entry["native"] == vocabulary["visual"]]
            selected = next((entry for entry in candidates if entry["id"] == kind), None)
            selected = selected or next((entry for entry in candidates if entry.get("default")), None)
            if selected and (selected.get("objects") or selected.get("container")):
                result[kind] = {
                    "kind": vocabulary["style"],
                    "visual": kind,
                    "objects": deepcopy(selected.get("objects") or {}),
                    "container": deepcopy(selected.get("container") or {}),
                }
        return result

    @property
    def assets(self) -> dict:
        return dict(self._assets)

    @property
    def asset_types(self) -> dict:
        return {name: entry["type"] for name, entry in (self._data.get("assets") or {}).items()}

    @property
    def registry(self) -> dict:
        return deepcopy(self._registry)

    @property
    def modes(self) -> dict:
        return deepcopy(self._modes)

    @property
    def components(self) -> dict:
        return {entry["id"]: deepcopy(entry) for entry in self._data.get("components", [])}

    def describe(self, identity: str, include_vocabulary: bool = False) -> dict:
        records = [(section, entry) for section in ("visuals", "figures", "slicers", "components") for entry in self._data.get(section, [])]
        found = [(section, entry) for section, entry in records if entry.get("id") == identity]
        if not found and ":" in identity:
            selected, name = identity.split(":", 1)
            found = [(section, entry) for section, entry in records if section == selected and entry.get("id") == name]
        if not found and include_vocabulary and identity in self._registry:
            entry = self._registry[identity]
            return {"section": "vocabulary", "id": identity, "native": entry["visual"], "roles": deepcopy(entry["roles"])}
        if len(found) != 1:
            message = "is ambiguous; include its section prefix" if found else "does not exist; visual-catalog list shows available ids"
            raise ProjectError(f"prebound catalog entry {identity!r} {message}")
        section, entry = found[0]
        return {"section": section, **deepcopy(entry)}

    def _records(self, key: str) -> list[dict]:
        records = self._data.get(key)
        if not isinstance(records, list) or not records:
            raise ProjectError(f"the prebound visual catalog needs a nonempty {key} list")
        ids = set()
        for entry in records:
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"] or entry["id"] in ids or "definition" not in entry:
                raise ProjectError(f"prebound {key} entries need unique ids and definitions")
            ids.add(entry["id"])
        return records

    def _ref(self, value, where: str):
        name = next(iter(value)) if isinstance(value, dict) and len(value) == 1 else value
        key = str(name)
        if key in self._bindings:
            return self._bindings[key]
        if self._ready:
            raise ProjectError(f"prebound catalog {where}: field {name!r} was not declared by the library")
        try:
            ref = self._fields.labelled(value)[0]
        except SpecError as error:
            raise ProjectError(f"prebound catalog {where}: {error}") from None
        self._bindings[key] = ref
        return ref

    def _validate_visual(self, entry: dict) -> None:
        definition = entry["definition"]
        if not isinstance(definition, dict):
            raise ProjectError(f"prebound visual {entry['id']} must hold a report visual definition")
        kind = _definition_kind(definition, self._vocabulary)
        vocabulary = self._vocabulary[kind]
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
                    self._ref(value, entry["id"])
        for key in ("reference",):
            if key in definition:
                self._ref(definition[key], entry["id"])
        if definition.get("sort"):
            self._ref(re.sub(r"\s+(?:asc|desc)$", "", definition["sort"], flags=re.I), entry["id"])
        for name, native in roles.items():
            if native == "Values" and name in definition:
                self._numeric[entry["id"]] = tuple(
                    index for index, value in enumerate(field_list(definition[name])) if self._ref(value, entry["id"]).type in NUMERIC
                )
        self._numeric.setdefault(entry["id"], ())

    def _validate_figure(self, entry: dict) -> None:
        value = entry["definition"]
        definition = value if isinstance(value, dict) else {value: None}
        names = [name for name in definition if name not in ("with", "trend")]
        if len(names) != 1 or self._ref(names[0], entry["id"]).kind != "Measure":
            raise ProjectError(f"prebound figure {entry['id']} must bind a model measure")
        if definition.get("trend") and self._ref(definition["trend"], entry["id"]).kind != "Column":
            raise ProjectError(f"prebound figure {entry['id']} trend must bind a model column")
        for reference in field_list(definition.get("with") or []):
            if isinstance(reference, dict):
                names = [name for name in reference if name != "detail"]
                if len(names) != 1:
                    raise ProjectError(f"prebound figure {entry['id']} has an invalid reference label")
                self._ref(names[0], entry["id"])
                if reference.get("detail"):
                    self._ref(reference["detail"], entry["id"])
            else:
                self._ref(reference, entry["id"])

    def _validate_slicer(self, entry: dict) -> None:
        if not isinstance(entry.get("definition"), str) or not isinstance(entry.get("mode"), str):
            raise ProjectError(f"prebound slicer {entry['id']} needs its fixed field and mode")
        match = re.fullmatch(r"(.*?\])\s+(\S+)(.*)", entry["definition"])
        if match is None or match.group(2) != entry["mode"]:
            raise ProjectError(f"prebound slicer {entry['id']} has an invalid fixed definition")
        ref = self._ref(match.group(1), entry["id"])
        if ref.kind != "Column" or entry.get("field_type") != _field_type(ref):
            raise ProjectError(f"prebound slicer {entry['id']} must retain its model column type")
        if not isinstance(entry.get("native"), str) or "native_mode" not in entry:
            raise ProjectError(f"prebound slicer {entry['id']} needs its native identity and mode")
        native = str(entry["native_mode"] or "").casefold()
        if native in ("between", "before", "after", "lessthan", "greaterthan") and entry["field_type"] == "text":
            raise ProjectError(f"prebound slicer {entry['id']} range requires a numeric or date binding")
        if native in ("relative", "relativetime", "relativedatepicker") and entry["field_type"] != "date":
            raise ProjectError(f"prebound slicer {entry['id']} relative mode requires a date binding")

    def _validate_component(self, entry: dict) -> None:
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
            expected = [self._ref(value, entry["id"]).field() for value in field_list(values)]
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
        self._validate_resources(definition, entry["id"])

    def _validate_resources(self, value, identity: str) -> None:
        if isinstance(value, dict):
            if "ResourcePackageItem" in value:
                resource = value["ResourcePackageItem"]
                if not isinstance(resource, dict) or resource.get("ItemName") not in (self._data.get("assets") or {}):
                    raise ProjectError(f"prebound component {identity} refers to an undeclared catalog resource")
            for child in value.values():
                self._validate_resources(child, identity)
        elif isinstance(value, list):
            for child in value:
                self._validate_resources(child, identity)

    @staticmethod
    def _slicer_identity(entry: dict) -> tuple[str, str | None]:
        return entry["native"], str(entry["native_mode"]).casefold() if entry["native_mode"] else None

    def summary(self) -> dict:
        natives = sorted({entry["native"] for entry in self._visuals})
        return {
            "model": self._data["model"],
            "model_name": self._model_name,
            "visuals": len(self._visuals),
            "figures": len(self._figures),
            "slicers": len(self._slicers),
            "native_data_visuals": natives,
            "visual_ids": [entry["id"] for entry in self._visuals],
            "figure_ids": [entry["id"] for entry in self._figures],
            "slicer_ids": [entry["id"] for entry in self._slicers],
            "components": deepcopy(self._data.get("components", [])),
        }

    def _adapt(self, entry: dict, kind: str) -> dict:
        source = entry["definition"]
        canonical = _definition_kind(source, self._vocabulary)
        roles = self._vocabulary[canonical]["roles"]
        target = self._registry[kind]["roles"]
        by_native = {}
        for name, native in target.items():
            by_native.setdefault(native, name)
        definition = {kind: deepcopy(source[canonical])}
        for name, value in source.items():
            if name == canonical:
                continue
            if name not in roles:
                definition[name] = deepcopy(value)
            elif roles[name] in by_native:
                definition[by_native[roles[name]]] = deepcopy(value)
            else:
                raise ProjectError(f"catalog visual {kind} does not expose its prebound {roles[name]} role")
        return definition

    def _values(self, entry: dict) -> list:
        definition = entry["definition"]
        kind = _definition_kind(definition, self._vocabulary)
        return next((field_list(definition[name]) for name, role in self._vocabulary[kind]["roles"].items() if role == "Values" and name in definition), [])

    def _bound_roles(self, entry: dict) -> dict[str, list]:
        definition = entry["definition"]
        mapping = self._vocabulary[_definition_kind(definition, self._vocabulary)]["roles"]
        fields = {}
        for key, role in mapping.items():
            if key in definition:
                fields.setdefault(role, []).extend(field_list(definition[key]))
        return fields

    def preview_variants(self, native: str) -> list[dict]:
        return [{"id": entry["id"], "bindings": deepcopy(self._bound_roles(entry))} for entry in self._visuals if entry["native"] == native]

    def _selected(self, slot, index: int) -> tuple[dict, str]:
        kind = slot.visual.get("visual")
        if not slot.visual and self._registry:
            kind = list(self._registry)[index % len(self._registry)]
        if kind not in self._registry:
            raise ProjectError("the staged visual identity is not in the catalog vocabulary")
        native = self._registry[kind]["visual"]
        records = [entry for entry in self._visuals if entry["native"] == native]
        pin = slot.visual.get("preview_component")
        if pin or kind not in self._vocabulary:
            explicit = next((entry for entry in records if entry["id"] == (pin or kind)), None)
            if explicit is not None:
                return explicit, kind
            if pin:
                raise ProjectError(f"preview component {pin!r} does not name a fixed {native} component")
        bars = slot.visual.get("databars") or []
        indexes = {item["index"] for item in bars}
        if self._registry[kind]["style"] == "grid":
            fitting = [entry for entry in records if indexes <= set(self._numeric[entry["id"]])]
            if fitting:
                defaults = [entry for entry in fitting if entry.get("default")]
                if defaults:
                    return defaults[0], kind
                leading = [entry for entry in fitting if (0 in self._numeric[entry["id"]]) == (0 in indexes)]
                candidates = leading or fitting
                return min(candidates, key=lambda entry: len(self._values(entry))), kind
            return max(records, key=lambda entry: len(self._numeric[entry["id"]])), kind
        legend = any(item.get("properties", {}).get("show") is True for item in slot.visual.get("objects", {}).get("legend", []))
        default = next(entry for entry in records if entry.get("default"))
        binding = slot.visual.get("legend_binding")
        if binding or legend:
            profile = self._authoring.get(native, {}).get("palette", {})
            if binding is None and slots.supports_legend("measures", self._bound_roles(default), profile):
                return default, kind
            compatible = [entry for entry in records if slots.supports_legend(binding or "series", self._bound_roles(entry), profile)]
            if compatible:
                return (default if default in compatible else compatible[0]), kind
        return default, kind


def visual(catalog: Catalog, slot, index: int = 0) -> dict:
    entry, kind = catalog._selected(slot, index)
    return catalog._adapt(entry, kind)


def figure(catalog: Catalog, slot, index: int = 0):
    if slot.figure.get("components"):
        if not catalog._composites:
            raise ProjectError("composite figure preview requires catalog report_defaults.composite_figures with synthetic measure bindings")
        record = catalog._composites[index % len(catalog._composites)]
        children = {}
        for child in slot.figure["components"]:
            role = child["role"]
            if role not in ("decoration", "unsupported"):
                children[child["id"]] = deepcopy(record["comparison" if role in ("comparison_label", "comparison_value") else role])
        return {record["primary"]: None, "components": children}
    records = [
        entry for entry in catalog._figures if not isinstance(entry["definition"], dict) or not any(key in entry["definition"] for key in ("with", "trend"))
    ]
    return deepcopy(records[index % len(records)]["definition"])


def slicer(catalog: Catalog, slot, modes: dict, index: int = 0) -> str:
    mode = slot.slicer.get("mode")
    identity = _mode_identity(modes.get(mode)) if mode else None
    desired = slot.slicer.get("field_type")
    records = [entry for entry in catalog._slicers if identity is None or catalog._slicer_identity(entry) == identity]
    if not records:
        raise ProjectError("the prebound slicer catalog has no entry for the configured native slicer identity")
    typed = [entry for entry in records if desired is None or entry["field_type"] == desired]
    records = typed or records
    exact = [entry for entry in records if entry["mode"] == mode]
    records = exact or records
    if (
        desired is None
        and mode
        and identity
        and identity[1] in ("between", "before", "after", "lessthan", "greaterthan", "relative", "relativetime", "relativedatepicker")
    ):
        dates = [entry for entry in records if entry["field_type"] == "date"]
        records = dates or records
    entry = records[index % len(records)]
    match = re.fullmatch(r"(.*?\])\s+(\S+)(.*)", entry["definition"])
    return match.group(1) + match.group(3)


def report(spec: dict, catalog: Catalog) -> dict:
    if not isinstance(spec, dict) or not isinstance(spec.get("pages"), list) or not spec["pages"]:
        raise ProjectError("preview composition needs a nonempty pages list")
    result = deepcopy(spec)
    if "banner" in result:
        result["banner"] = _report_hook(result["banner"], "banner", catalog)
    result["pages"] = [_report_page(page, catalog) for page in result["pages"]]
    return result


def _report_hook(value, name: str, catalog: Catalog):
    if type(value) is not bool:
        raise ProjectError(f"preview {name} is true or false; its fixed measure belongs in catalog report_defaults")
    if not value:
        return None
    fixed = catalog.report_defaults.get(name)
    if not isinstance(fixed, str):
        raise ProjectError(f"the prebound catalog has no fixed {name} measure")
    return fixed


def _report_page(page: dict, catalog: Catalog) -> dict:
    if not isinstance(page, dict):
        raise ProjectError("preview pages, views and tooltips must be mappings")
    result = deepcopy(page)
    if "headline" in result:
        result["headline"] = _report_hook(result["headline"], "headline", catalog)
    for section in ("visuals", "figures", "strip", "slicers"):
        if section in result:
            if not isinstance(result[section], list):
                raise ProjectError(f"preview {section} must be a list of catalog references")
            result[section] = [_report_reference(value, section, catalog) for value in result[section]]
    if "tooltip" in result:
        result["tooltip"] = _report_page(result["tooltip"], catalog)
    if "views" in result:
        if not isinstance(result["views"], list):
            raise ProjectError("preview views must be a list")
        result["views"] = [_report_page(view, catalog) for view in result["views"]]
    return result


def _report_reference(value, section: str, catalog: Catalog):
    if section == "visuals" and isinstance(value, dict) and "text" in value and not (set(value) - {"text", "body", "width"}):
        return deepcopy(value)
    if not isinstance(value, dict) or not isinstance(value.get("catalog"), str):
        raise ProjectError(f"preview {section} entries must select a fixed catalog reference")
    entry = catalog.describe(value["catalog"])
    expected = {"visuals", "components"} if section == "visuals" else {"figures" if section == "strip" else section}
    if entry["section"] not in expected:
        raise ProjectError(f"preview {section} cannot use a catalog entry from {entry['section']}")
    allowed = {"catalog", "width"} if entry["section"] == "components" else {"catalog"}
    if entry["section"] == "visuals":
        allowed |= {"title", "subtitle", "width", "labels", "heatmap", "databars"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ProjectError(f"preview catalog reference cannot override {unknown[0]}; model bindings stay in the catalog")
    if entry["section"] == "components":
        return {"catalog_component": entry["id"], **({"width": value["width"]} if "width" in value else {})}
    if entry["section"] == "visuals":
        result = catalog._adapt(entry, entry["id"])
        if "title" in value:
            result[entry["id"]] = value["title"]
        result.update({key: deepcopy(item) for key, item in value.items() if key not in ("catalog", "title")})
        return result
    result = deepcopy(entry["definition"])
    if section == "strip" and not isinstance(result, str):
        raise ProjectError("preview strip references must select simple catalog figures without context or trends")
    return result


def normalized_style(catalog: Catalog, style: dict, definition: dict, registry: dict | None = None) -> dict:
    result = deepcopy(style)
    registry = registry or catalog._registry
    kind = _definition_kind(definition, registry)
    native = registry[kind]["visual"]
    pin = style.get("preview_component")
    selected = next(
        (entry for entry in catalog._visuals if entry["native"] == native and (not pin or entry["id"] == pin) and catalog._adapt(entry, kind) == definition),
        None,
    )
    if selected is None:
        raise ProjectError("preview appearance must be applied to a prebound catalog definition")
    for section in ("objects", "container"):
        merged = deepcopy(selected.get(section) or {})
        for key, entries in result.get(section, {}).items():
            pbir.merge_entries(merged, key, deepcopy(entries))
        result[section] = merged
    bars = result.get("databars") or []
    if not bars:
        return result
    values = next((field_list(definition[name]) for name, role in registry[kind]["roles"].items() if role == "Values" and name in definition), [])
    numeric = [index for index, value in enumerate(values) if catalog._ref(value, "selected component").type in NUMERIC]
    if not numeric:
        raise ProjectError("the prebound grid catalog needs numeric fields for formatting")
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
        raise ProjectError("preview slicer appearance requires a prebound catalog field")
    result["field_type"] = _field_type(catalog._ref(match.group(1), "selected slicer"))
    return result
