import re
from copy import deepcopy

from .... import config
from ....errors import SpecError
from ... import specyaml
from .. import authoring, cost, palette, pbir, slots
from ..fields import Ref, field_list
from ..template.files import COMMON_KEYS
from ..template.options import visual_effect_problems, visual_options
from ..theme import fill
from .base import Base

MESSAGES_PATH = ("messages", "core", "report.yaml")
_SORT = re.compile(r"^(.*?)(?:\s+(asc|desc))?$", re.I)


class Data(Base):
    def data_visual(
        self, spec: dict, filter_prefix: str, hover: list[Ref] = (), tooltip_page: str | None = None, override: dict | None = None
    ) -> tuple[dict, list[dict], bool]:
        kind = self._kind(spec)
        if kind == "catalog_component":
            unknown = specyaml.unknown_keys(spec, {"catalog_component", "width"})
            if unknown:
                raise SpecError(f"catalog component: {unknown[0]}; allowed catalog_component, width")
            identity = spec[kind]
            component = self.catalog_components.get(identity)
            if component is None:
                raise SpecError(f"catalog component {identity!r} is not installed")
            visual = deepcopy(component["definition"])
            for part, target in (("objects", "objects"), ("container", "visualContainerObjects")):
                for key, entries in pbir.styled(fill((override or {}).get(part) or {}, self.theme.values())).items():
                    pbir.merge_entries(visual.setdefault(target, {}), key, entries)
            definition = self.visual_authoring.get(visual["visualType"])
            for part in ("objects", "visualContainerObjects"):
                if part in visual:
                    visual[part] = authoring.native_objects(definition, visual[part], part)
            return visual, [], bool(visual.get("query", {}).get("queryState"))
        held = override or {}
        if not self._fits(kind, held):
            override = {"container": held["container"]} if kind != "text" and held.get("container") else None
        preset = deepcopy(self.catalog_defaults.get(kind) or {})
        for part in ("objects", "container"):
            base = preset.setdefault(part, {})
            for key, entries in (override or {}).get(part, {}).items():
                pbir.merge_entries(base, key, deepcopy(entries))
        if preset and self.catalog_defaults.get(kind):
            override = {**preset, **{key: value for key, value in (override or {}).items() if key not in ("objects", "container")}}
        gaps = (override or {}).get("unrepresented", [])
        override = fill({key: value for key, value in (override or {}).items() if key not in ("unrepresented", "preview_component")}, self.theme.values())
        if kind == "text":
            unknown = specyaml.unknown_keys(spec, {"text", "body", "width"})
            if unknown:
                raise SpecError(f"text '{spec['text']}': {unknown[0]}; allowed body, width")
            return self.text(str(spec["text"]), None if spec.get("body") is None else str(spec["body"])), [], False
        entry = self.registry[kind]
        problems = visual_effect_problems({**override, "visual": kind}, self.registry)
        if problems:
            raise SpecError(config.data(*MESSAGES_PATH)["visuals"]["effects"].format(kind=kind, value=spec[kind], problems=config.listed(problems)))
        definition = self.visual_authoring.get(entry["visual"])
        override["objects"] = authoring.native_objects(definition, override.get("objects") or {})
        override["container"] = authoring.native_objects(definition, override.get("container") or {}, "visualContainerObjects")
        spec = dict(spec)
        for option in ("heatmap", "databars"):
            if option not in override:
                continue
            if option in visual_options(entry):
                spec[option] = False if option == "databars" else override[option]
            elif override[option]:
                raise SpecError(f"{kind} '{spec[kind]}': the template slot requests {option}; choose a visual supporting that effect")
        allowed = {kind, *entry["roles"], *COMMON_KEYS, *visual_options(entry)}
        unknown = specyaml.unknown_keys(spec, allowed)
        if unknown:
            raise SpecError(
                config.data(*MESSAGES_PATH)["visuals"]["allowed"].format(
                    kind=kind, value=spec[kind], unknown=unknown[0], allowed=config.listed(sorted(allowed - {kind}))
                )
            )
        refs: dict[str, list[tuple[Ref, str | None]]] = {}
        for key, role in entry["roles"].items():
            if key in spec:
                refs.setdefault(role, []).extend(self.fields.labelled(v) for v in field_list(spec[key]))
        if not refs:
            raise SpecError(config.data(*MESSAGES_PATH)["visuals"]["no_fields"].format(kind=kind, value=spec[kind], roles=config.listed(entry["roles"])))
        for gap in gaps:
            note = f"{kind} {spec[kind]!r}: unrepresented source feature {gap['feature']!r} at {gap['box']}"
            if note not in self.notes:
                self.notes.append(note)
        binding = override.get("legend_binding")
        if binding and not slots.supports_legend(binding, refs, (definition or {}).get("palette", {})):
            note = f"{kind} {spec[kind]!r}: the current fields cannot show the reviewed {binding} legend"
            if note not in self.notes:
                self.notes.append(note)
        plotted = {r.prop for items in refs.values() for r, _ in items}
        if entry["style"] == "chart" and hover and self.rule("behaviour")["charts_show_card_tooltips"]:
            extra = [(r, None) for r in hover if r.prop not in plotted]
            if extra:
                refs["Tooltips"] = [*refs.get("Tooltips", []), *extra]
        state = {role: {"projections": [r.projection(label) for r, label in items]} for role, items in refs.items()}
        note = cost.grid_warning(kind, str(spec[kind]), entry, state, self.rules)
        if note:
            self.notes.append(note)
        visual = {"visualType": entry["visual"], "query": {"queryState": state}}
        if spec.get("sort"):
            visual["query"]["sortDefinition"] = self._sort(spec["sort"])
        bare = {role: [r for r, _ in items] for role, items in refs.items()}
        visual["objects"] = self._style(entry, spec, bare, override.get("gradient"), override.get("objects"), override.get("palette"))
        if spec.get("reference"):
            visual["objects"] |= self._reference_line(kind, spec, entry)
        section = (
            entry["style"] if isinstance(self.theme.styles.get(entry["style"]), dict) and "container" in self.theme.styles[entry["style"]] else "container"
        )
        visual["visualContainerObjects"] = self._container(section, spec[kind] if isinstance(spec[kind], str) else "")
        if spec.get("subtitle") is not None:
            if not isinstance(spec["subtitle"], str):
                raise SpecError(f"{kind} '{spec[kind]}': subtitle must be text")
            pbir.properties(visual["visualContainerObjects"], "subTitle").update({"show": pbir.literal(True), "text": pbir.literal(spec["subtitle"])})
        if entry["style"] == "chart" and tooltip_page:
            visual["visualContainerObjects"]["visualTooltip"] = [
                {"properties": {"show": pbir.literal(True), "type": pbir.literal("Canvas"), "section": pbir.literal(tooltip_page)}}
            ]
        styled = pbir.styled(override.get("objects") or {})
        gradient = any(
            "FillRule" in item.get("properties", {}).get("fill", {}).get("solid", {}).get("color", {}).get("expr", {})
            for item in [*visual["objects"].get("dataPoint", []), *styled.get("dataPoint", [])]
        )
        if override.get("palette") and not gradient:
            profile = (self.visual_authoring.get(entry["visual"]) or {}).get("palette")
            for key, entries in palette.objects(override["palette"], bare, self.palette_members, profile).items():
                pbir.merge_entries(visual["objects"], key, entries)
        for key, entries in styled.items():
            pbir.merge_entries(visual["objects"], key, entries)
        if override.get("databars"):
            self._scoped_databars(visual["objects"], bare.get("Values", []), override["databars"], kind, str(spec[kind]))
        self._complete_databar_colors(visual["objects"])
        for key, entries in pbir.panel_container(override.get("container") or {}).items():
            pbir.merge_entries(visual["visualContainerObjects"], key, entries)
        visual["objects"] = authoring.native_objects(definition, visual["objects"])
        visual["visualContainerObjects"] = authoring.native_objects(definition, visual["visualContainerObjects"], "visualContainerObjects")
        filters = [self.fields.filter(f, f"{filter_prefix}_f{i}") for i, f in enumerate(field_list(spec.get("filters") or []))]
        if spec.get("top") is not None:
            filters.append(self._top(kind, spec, bare, f"{filter_prefix}_top"))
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
        ref = self.fields.ref(str(spec["reference"]))
        if entry["style"] != "chart" or ref.kind != "Measure":
            raise SpecError(f"{kind} '{spec[kind]}': reference names a measure drawn as a line across a chart")
        props = pbir.properties(self._objects("reference_line"), "line")
        props = {"show": props.pop("show", pbir.literal(True)), "displayName": pbir.literal(ref.prop), "value": {"expr": ref.field()}, **props}
        horizontal = entry["visual"].endswith("BarChart") and not entry["visual"].endswith("ColumnChart")
        return {("xAxisReferenceLine" if horizontal else "y1AxisReferenceLine"): [{"properties": props, "selector": {"id": "0"}}]}

    def _top(self, kind: str, spec: dict, refs: dict[str, list[Ref]], name: str) -> dict:
        columns = [r for role in refs.values() for r in role if r.kind == "Column"]
        if not columns:
            raise SpecError(f"{kind} '{spec[kind]}': top needs a column to rank (the category, or the first column of a table)")
        return self.fields.top(spec["top"], columns[0], name)

    def _kind(self, spec: dict) -> str:
        kinds = [k for k in spec if k in self.kinds()]
        if len(kinds) != 1:
            raise SpecError(config.data(*MESSAGES_PATH)["visuals"]["type_key"].format(spec=spec, kinds=config.listed(sorted(self.kinds()))))
        return kinds[0]

    def _sort(self, text: str) -> dict:
        match = _SORT.match(str(text).strip())
        direction = "Descending" if (match.group(2) or "").lower() == "desc" else "Ascending"
        return {"sort": [{"field": self.fields.ref(match.group(1)).field(), "direction": direction}], "isDefaultSort": True}
