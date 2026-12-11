import re
from copy import deepcopy

from .... import config, datafiles
from ....errors import SpecError
from ... import specyaml
from .. import authoring, cost, palette, pbir, slots
from ..fields import Ref, field_list
from ..template.files import COMMON_KEYS
from ..template.options import KNOWN_OPTIONS, visual_effect_problems, visual_options
from ..theme import fill
from .styling import Styling


class Data(Styling):
    def data_visual(
        self, spec: dict, filter_prefix: str, hover: list[Ref] = (), tooltip_page: str | None = None, override: dict | None = None
    ) -> tuple[dict, list[dict], bool]:
        texts, given, vocab = self._texts(), self._keys(), pbir.names()
        visual_keys, query_keys, names, props = vocab["visual_config"], vocab["visual_query"], vocab["objects"], vocab["properties"]
        objects_key, container_key = visual_keys["objects"], visual_keys["container_objects"]
        kind = self._kind(spec)
        if kind == given["catalog_component"]:
            return self._catalog_visual(spec, kind, given, texts, override, visual_keys, query_keys, objects_key, container_key, filter_prefix)
        override, gaps = self._data_override(kind, given, override)
        if kind == given["text_box"]:
            text, body = given["text_box"], given["text_box_body"]
            unknown = specyaml.unknown_keys(spec, {text, body, given["visual_width"]})
            if unknown:
                raise SpecError(texts["text_keys"].format(text=spec[text], unknown=unknown[0]))
            return self.text(str(spec[text]), None if spec.get(body) is None else str(spec[body])), [], False
        entry = self.registry[kind]
        problems = visual_effect_problems({**override, "visual": kind}, self.registry)
        if problems:
            raise SpecError(texts["effects"].format(kind=kind, value=spec[kind], problems=config.listed(problems)))
        definition = self.visual_authoring.get(entry["visual"])
        override["objects"] = authoring.native_objects(definition, override.get("objects") or {})
        override["container"] = authoring.native_objects(definition, override.get("container") or {}, container_key)
        spec = self._option_spec(spec, kind, entry, override, texts)
        refs, chart = self._data_refs(spec, kind, entry, texts, gaps, override, definition, vocab, hover)
        visual, bare = self._query_visual(spec, kind, entry, given, override, refs, visual_keys, query_keys, objects_key)
        self._data_container(visual, spec, kind, entry, given, texts, vocab, names, props, container_key, chart, tooltip_page)
        styled = pbir.styled(override.get("objects") or {})
        self._data_objects(visual, spec, kind, entry, override, styled, bare, vocab, names, props, objects_key)
        for key, entries in pbir.panel_container(override.get("container") or {}).items():
            pbir.merge_entries(visual[container_key], key, entries)
        visual[objects_key] = authoring.native_objects(definition, visual[objects_key])
        visual[container_key] = authoring.native_objects(definition, visual[container_key], container_key)
        return self._data_filters(visual, spec, kind, given, bare, filter_prefix)

    def _catalog_visual(
        self,
        spec: dict,
        kind: str,
        given: dict,
        texts: dict,
        override: dict | None,
        visual_keys: dict,
        query_keys: dict,
        objects_key: str,
        container_key: str,
        filter_prefix: str,
    ) -> tuple[dict, list[dict], bool]:
        unknown = specyaml.unknown_keys(spec, {given["catalog_component"], given["visual_width"]})
        if unknown:
            raise SpecError(texts["catalog_keys"].format(unknown=unknown[0]))
        identity = spec[kind]
        component = self.catalog_components.get(identity)
        if component is None:
            raise SpecError(texts["catalog_missing"].format(identity=identity))
        visual = deepcopy(component["definition"])
        for part, target in (("objects", objects_key), ("container", container_key)):
            for key, entries in pbir.styled(fill((override or {}).get(part) or {}, self.theme.values())).items():
                pbir.merge_entries(visual.setdefault(target, {}), key, entries)
        definition = self.visual_authoring.get(visual[visual_keys["visual_type"]])
        for part in (objects_key, container_key):
            if part in visual:
                visual[part] = authoring.native_objects(definition, visual[part], part)
        named, key = self._values()["filter_names"]["slicer"], pbir.names()["filter"]["name"]
        filters = [{**card, key: named.format(prefix=filter_prefix)} for card in deepcopy(component.get("filters") or [])]
        return visual, filters, bool(visual.get(visual_keys["query"], {}).get(query_keys["query_state"]))

    def _data_override(self, kind: str, given: dict, override: dict | None) -> tuple[dict, list]:
        held = override or {}
        if not self._fits(kind, held):
            override = {"container": held["container"]} if kind != given["text_box"] and held.get("container") else None
        preset = deepcopy(self.catalog_defaults.get(kind) or {})
        for part in ("objects", "container"):
            base = preset.setdefault(part, {})
            for key, entries in (override or {}).get(part, {}).items():
                pbir.merge_entries(base, key, deepcopy(entries))
        if preset and self.catalog_defaults.get(kind):
            override = {**preset, **{key: value for key, value in (override or {}).items() if key not in ("objects", "container")}}
        gaps = (override or {}).get("unrepresented", [])
        override = fill({key: value for key, value in (override or {}).items() if key not in ("unrepresented", "preview_component")}, self.theme.values())
        return override, gaps

    def _option_spec(self, spec: dict, kind: str, entry: dict, override: dict, texts: dict) -> dict:
        spec = dict(spec)
        for option in KNOWN_OPTIONS:
            if option not in override:
                continue
            if option in visual_options(entry):
                spec[option] = False if option == config.data(*datafiles.REPORT_TEMPLATE)["options"]["databars"] else override[option]
            elif override[option]:
                raise SpecError(texts["slot_option"].format(kind=kind, value=spec[kind], option=option))
        allowed = {kind, *entry["roles"], *COMMON_KEYS, *visual_options(entry)}
        unknown = specyaml.unknown_keys(spec, allowed)
        if unknown:
            raise SpecError(texts["allowed"].format(kind=kind, value=spec[kind], unknown=unknown[0], allowed=config.listed(sorted(allowed - {kind}))))
        return spec

    def _data_refs(
        self, spec: dict, kind: str, entry: dict, texts: dict, gaps: list, override: dict, definition: dict | None, vocab: dict, hover: list[Ref]
    ) -> tuple[dict, str]:
        refs: dict[str, list[tuple[Ref, str | None]]] = {}
        for key, role in entry["roles"].items():
            if key in spec:
                refs.setdefault(role, []).extend(self.fields.labelled(v) for v in field_list(spec[key]))
        if not refs:
            raise SpecError(texts["no_fields"].format(kind=kind, value=spec[kind], roles=config.listed(entry["roles"])))
        for gap in gaps:
            note = texts["unrepresented"].format(kind=kind, value=spec[kind], feature=gap["feature"], box=gap["box"])
            if note not in self.notes:
                self.notes.append(note)
        binding = override.get("legend_binding")
        if binding and not slots.supports_legend(binding, refs, (definition or {}).get("palette", {})):
            note = texts["legend"].format(kind=kind, value=spec[kind], binding=binding)
            if note not in self.notes:
                self.notes.append(note)
        plotted = {r.prop for items in refs.values() for r, _ in items}
        chart, tooltips = config.data(*datafiles.REPORT_SLOTS)["visual_kinds"]["chart"], vocab["visual_roles"]["tooltips"]
        if entry["style"] == chart and hover and self.rule("behaviour")["charts_show_card_tooltips"]:
            extra = [(r, None) for r in hover if r.prop not in plotted]
            if extra:
                refs[tooltips] = [*refs.get(tooltips, []), *extra]
        return refs, chart

    def _query_visual(
        self, spec: dict, kind: str, entry: dict, given: dict, override: dict, refs: dict, visual_keys: dict, query_keys: dict, objects_key: str
    ) -> tuple[dict, dict]:
        state = {role: {query_keys["projections"]: [r.projection(label) for r, label in items]} for role, items in refs.items()}
        note = cost.grid_warning(kind, str(spec[kind]), entry, state, self.rules)
        if note:
            self.notes.append(note)
        visual = {visual_keys["visual_type"]: entry["visual"], visual_keys["query"]: {query_keys["query_state"]: state}}
        if spec.get(given["visual_sort"]):
            visual[visual_keys["query"]][query_keys["sort_definition"]] = self._sort(spec[given["visual_sort"]])
        bare = {role: [r for r, _ in items] for role, items in refs.items()}
        visual[objects_key] = self._style(entry, spec, bare, override.get("gradient"), override.get("objects"), override.get("palette"))
        if spec.get(given["visual_reference"]):
            visual[objects_key] |= self._reference_line(kind, spec, entry)
        return visual, bare

    def _data_container(
        self,
        visual: dict,
        spec: dict,
        kind: str,
        entry: dict,
        given: dict,
        texts: dict,
        vocab: dict,
        names: dict,
        props: dict,
        container_key: str,
        chart: str,
        tooltip_page: str | None,
    ) -> None:
        section = (
            entry["style"] if isinstance(self.theme.styles.get(entry["style"]), dict) and "container" in self.theme.styles[entry["style"]] else "container"
        )
        visual[container_key] = self._container(section, spec[kind] if isinstance(spec[kind], str) else "")
        subtitle = given["visual_subtitle"]
        if spec.get(subtitle) is not None:
            if not isinstance(spec[subtitle], str):
                raise SpecError(texts["subtitle"].format(kind=kind, value=spec[kind]))
            pbir.properties(visual[container_key], names["subtitle"]).update({props["show"]: pbir.literal(True), props["text"]: pbir.literal(spec[subtitle])})
        if entry["style"] == chart and tooltip_page:
            canvas = vocab["visual_tooltip_values"]["canvas"]
            visual[container_key][names["visual_tooltip"]] = [
                {names["properties"]: {props["show"]: pbir.literal(True), props["type"]: pbir.literal(canvas), props["section"]: pbir.literal(tooltip_page)}}
            ]

    def _data_objects(
        self,
        visual: dict,
        spec: dict,
        kind: str,
        entry: dict,
        override: dict,
        styled: dict,
        bare: dict,
        vocab: dict,
        names: dict,
        props: dict,
        objects_key: str,
    ) -> None:
        query, paint, data_point = vocab["query"], vocab["fill"], names["data_point"]
        gradient = any(
            query["fill_rule"]
            in item.get(names["properties"], {}).get(props["fill"], {}).get(paint["solid"], {}).get(paint["color"], {}).get(query["expr"], {})
            for item in [*visual[objects_key].get(data_point, []), *styled.get(data_point, [])]
        )
        if override.get("palette") and not gradient:
            profile = (self.visual_authoring.get(entry["visual"]) or {}).get("palette")
            for key, entries in palette.objects(override["palette"], bare, self.palette_members, profile).items():
                pbir.merge_entries(visual[objects_key], key, entries)
        for key, entries in styled.items():
            pbir.merge_entries(visual[objects_key], key, entries)
        if override.get("databars"):
            self._scoped_databars(visual[objects_key], bare.get(vocab["visual_roles"]["values"], []), override["databars"], kind, str(spec[kind]))
        self._complete_databar_colors(visual[objects_key])

    def _data_filters(self, visual: dict, spec: dict, kind: str, given: dict, bare: dict, filter_prefix: str) -> tuple[dict, list[dict], bool]:
        named = self._values()["filter_names"]
        filters = [
            self.fields.filter(f, named["field"].format(prefix=filter_prefix, index=i), True)
            for i, f in enumerate(field_list(spec.get(given["visual_filters"]) or []))
        ]
        if spec.get(given["visual_top"]) is not None:
            filters.append(self._top(kind, spec, bare, named["top"].format(prefix=filter_prefix)))
        return visual, filters, True

    def _fits(self, kind: str, held: dict) -> bool:
        entry = self.registry.get(kind)
        if not held:
            return True
        if entry is None:
            return False
        identity = held.get("visual")
        return held.get("kind") == entry["style"] and (not identity or (identity in self.registry and self.registry[identity]["visual"] == entry["visual"]))

    def _reference_line(self, kind: str, spec: dict, entry: dict) -> dict:
        vocab = pbir.names()
        names, props, query, suffixes = vocab["objects"], vocab["properties"], vocab["query"], vocab["visual_type_suffixes"]
        ref = self.fields.ref(str(spec[self._keys()["visual_reference"]]))
        if entry["style"] != config.data(*datafiles.REPORT_SLOTS)["visual_kinds"]["chart"] or ref.kind != query["measure"]:
            raise SpecError(self._texts()["reference_line"].format(kind=kind, value=spec[kind]))
        line = pbir.properties(self._objects("reference_line"), "line")
        line = {
            props["show"]: line.pop(props["show"], pbir.literal(True)),
            props["display_name"]: pbir.literal(ref.prop),
            props["value"]: {query["expr"]: ref.field()},
            **line,
        }
        horizontal = entry["visual"].endswith(suffixes["bar"]) and not entry["visual"].endswith(suffixes["column"])
        axis = names["x_axis_reference_line"] if horizontal else names["y1_axis_reference_line"]
        return {axis: [{names["properties"]: line, names["selector"]: {vocab["selector"]["id"]: vocab["selector_values"]["reference_line"]}}]}

    def _top(self, kind: str, spec: dict, refs: dict[str, list[Ref]], name: str) -> dict:
        column = pbir.names()["query"]["column"]
        columns = [r for role in refs.values() for r in role if r.kind == column]
        if not columns:
            raise SpecError(self._texts()["top_column"].format(kind=kind, value=spec[kind]))
        return self.fields.top(spec[self._keys()["visual_top"]], columns[0], name)

    def _kind(self, spec: dict) -> str:
        kinds = [k for k in spec if k in self.kinds()]
        if len(kinds) != 1:
            raise SpecError(self._texts()["type_key"].format(spec=spec, kinds=config.listed(sorted(self.kinds()))))
        return kinds[0]

    def _sort(self, text: str) -> dict:
        vocab, written = pbir.names(), self._values()["sort"]
        keys, directions = vocab["sort_definition"], vocab["sort_definition_values"]
        match = re.match(written["pattern"], str(text).strip(), re.I)
        direction = directions["descending"] if (match.group(2) or "").lower() == written["descending"] else directions["ascending"]
        return {keys["sort"]: [{keys["field"]: self.fields.ref(match.group(1)).field(), keys["direction"]: direction}], keys["is_default_sort"]: True}
