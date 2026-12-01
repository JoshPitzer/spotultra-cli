from copy import deepcopy
from pathlib import Path

from ..... import config, datafiles
from .....core import visual_vocabulary
from .....core.catalog import content as catalog_content
from .....core.catalog import layout as catalog_layout
from .....core.project import MODEL_FILE
from .....core.report import palette
from .....core.report.fields import Fields, field_list
from .....errors import ProjectError, SpecError
from .....exchange import layout
from . import terms, validation


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["templates"]["library"]


def _keys() -> dict:
    return layout.names()["template_library"]


class Catalog:
    def __init__(self, data: dict, model, registry: dict, modes: dict):
        if not isinstance(data, dict) or data.get("model") != MODEL_FILE:
            raise ProjectError(_messages()["no_model"])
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
            self._numeric[entry["id"]] = validation.visual(self, entry)
        for entry in self._figures:
            validation.figure(self, entry)
        for entry in self._slicers:
            validation.slicer(self, entry)
        for entry in self._components:
            validation.component(self, entry)
        validation.completeness(self)
        self._composites = validation.composites(self)
        self._ready = True

    @classmethod
    def read(cls, path: Path, model, registry: dict, modes: dict):
        path = Path(path)
        data = visual_vocabulary.definitions(path)
        result = cls(data, model, registry, modes)
        authoring = path.parent.parent
        if authoring.name == catalog_layout.SETTINGS_DIR:
            authoring = catalog_content.visual_authoring_dir(authoring.parent).parent
        result._authoring = catalog_content.read_visual_authoring(authoring)
        for entry in result._authoring.values():
            palette.validate(entry["palette"])
        native_types = {entry["native"] for section in (result._visuals, result._slicers, result._components) for entry in section}
        native_types.add(config.data(*datafiles.FORMATS_PBIR)["visual_types"]["card"])
        missing = native_types - set(result._authoring)
        if missing:
            raise ProjectError(_messages()["authoring_incomplete"].format(natives=config.listed(sorted(missing))))
        result._assets = validation.assets(data, path.parent.resolve())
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

    @property
    def visuals(self) -> list[dict]:
        return deepcopy(self._visuals)

    @property
    def figures(self) -> list[dict]:
        return deepcopy(self._figures)

    @property
    def slicers(self) -> list[dict]:
        return deepcopy(self._slicers)

    @property
    def composites(self) -> list:
        return deepcopy(self._composites)

    @property
    def declared_assets(self) -> dict:
        return deepcopy(self._data.get("assets") or {})

    def numeric(self, identity: str) -> tuple:
        return self._numeric[identity]

    def describe(self, identity: str, include_vocabulary: bool = False) -> dict:
        selected = self.lookup(identity, include_vocabulary)
        if selected is None:
            raise ProjectError(_messages()["unknown_entry"].format(identity=identity))
        return selected

    def lookup(self, identity: str, include_vocabulary: bool = False) -> dict | None:
        keys = _keys()
        separator, section_key = keys["section_separator"], keys["entry"]["section"]
        records = [(section, entry) for section in ("visuals", "figures", "slicers", "components") for entry in self._data.get(section, [])]
        found = [(section, entry) for section, entry in records if entry.get("id") == identity]
        if not found and separator in identity:
            selected, name = identity.split(separator, 1)
            found = [(section, entry) for section, entry in records if section == selected and entry.get("id") == name]
        if not found and include_vocabulary and identity in self._registry:
            entry = self._registry[identity]
            return {section_key: "vocabulary", "id": identity, "native": entry["visual"], "roles": deepcopy(entry["roles"])}
        if not found:
            return None
        if len(found) > 1:
            raise ProjectError(_messages()["ambiguous_entry"].format(identity=identity))
        section, entry = found[0]
        return {section_key: section, **deepcopy(entry)}

    def _records(self, key: str) -> list[dict]:
        records = self._data.get(key)
        if not isinstance(records, list) or not records:
            raise ProjectError(_messages()["empty_section"].format(key=key))
        ids = set()
        for entry in records:
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"] or entry["id"] in ids or "definition" not in entry:
                raise ProjectError(_messages()["entry_ids"].format(key=key))
            ids.add(entry["id"])
        return records

    def ref(self, value, where: str):
        name = next(iter(value)) if isinstance(value, dict) and len(value) == 1 else value
        key = str(name)
        if key in self._bindings:
            return self._bindings[key]
        if self._ready:
            raise ProjectError(_messages()["undeclared_field"].format(where=where, name=name))
        try:
            ref = self._fields.labelled(value)[0]
        except SpecError as error:
            raise ProjectError(_messages()["bad_field"].format(where=where, error=error)) from None
        self._bindings[key] = ref
        return ref

    @staticmethod
    def slicer_identity(entry: dict) -> tuple[str, str | None]:
        return entry["native"], str(entry["native_mode"]).casefold() if entry["native_mode"] else None

    def summary(self) -> dict:
        natives = sorted({entry["native"] for entry in self._visuals})
        shown, keys = layout.names()["result"], _keys()["summary"]
        return {
            shown["model"]: self._data["model"],
            keys["model_name"]: self._model_name,
            shown["visuals"]: len(self._visuals),
            keys["figures"]: len(self._figures),
            keys["slicers"]: len(self._slicers),
            keys["native_data_visuals"]: natives,
            keys["visual_ids"]: [entry["id"] for entry in self._visuals],
            keys["figure_ids"]: [entry["id"] for entry in self._figures],
            keys["slicer_ids"]: [entry["id"] for entry in self._slicers],
            keys["components"]: deepcopy(self._data.get("components", [])),
        }

    def adapt(self, entry: dict, kind: str) -> dict:
        source = entry["definition"]
        canonical = terms.definition_kind(source, self._vocabulary)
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
                raise ProjectError(_messages()["role_unexposed"].format(kind=kind, role=roles[name]))
        return definition

    def value_fields(self, entry: dict) -> list:
        definition = entry["definition"]
        kind = terms.definition_kind(definition, self._vocabulary)
        return next(
            (field_list(definition[name]) for name, role in self._vocabulary[kind]["roles"].items() if role == terms.VALUES_ROLE and name in definition), []
        )

    def bound_roles(self, entry: dict) -> dict[str, list]:
        definition = entry["definition"]
        mapping = self._vocabulary[terms.definition_kind(definition, self._vocabulary)]["roles"]
        fields = {}
        for key, role in mapping.items():
            if key in definition:
                fields.setdefault(role, []).extend(field_list(definition[key]))
        return fields

    def preview_variants(self, native: str) -> list[dict]:
        identity, bindings = layout.names()["result"]["id"], _keys()["variant"]["bindings"]
        return [{identity: entry["id"], bindings: deepcopy(self.bound_roles(entry))} for entry in self._visuals if entry["native"] == native]
