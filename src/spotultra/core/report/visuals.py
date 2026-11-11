import re
from copy import deepcopy

from ...errors import SpecError
from .. import specyaml
from . import authoring, cost, palette, pbir, slots
from .fields import Fields, Ref, field_list
from .theme import COMMON_KEYS, Theme, fill, visual_effect_problems, visual_options


def _stated(objects: dict, name: str, key: str):
    found = None
    for entry in objects.get(name, []):
        value = entry.get("properties", {}).get(key, {})
        raw = value.get("expr", {}).get("Literal", {}).get("Value") if isinstance(value, dict) else None
        if raw is None:
            continue
        found = raw == "true" if raw in ("true", "false") else float(raw[:-1]) if raw.endswith("D") else raw.strip("'")
    return found


_SORT = re.compile(r"^(.*?)(?:\s+(asc|desc))?$", re.I)


RANGE_MODES = ("between", "before", "after", "lessthan", "greaterthan")
RELATIVE_MODES = ("relative", "relativetime", "relativedatepicker")


class VisualFactory:
    def __init__(
        self,
        theme: Theme,
        fields: Fields,
        registry: dict[str, dict],
        rules: dict | None = None,
        palette_members: dict | None = None,
        catalog_defaults: dict | None = None,
        catalog_components: dict | None = None,
        visual_authoring: dict | None = None,
    ):
        self.theme, self.fields, self.registry, self.rules = theme, fields, registry, rules or {}
        self.palette_members = palette_members or {}
        self.catalog_defaults = catalog_defaults or {}
        self.catalog_components = catalog_components or {}
        self.visual_authoring = visual_authoring or {}
        self.notes: list[str] = []

    def kinds(self) -> set[str]:
        return set(self.registry) | {"text", "catalog_component"}

    def rule(self, section: str) -> dict:
        value = self.rules.get(section)
        if not isinstance(value, dict):
            raise SpecError(f"rules.yaml has no `{section}` section")
        return value

    def _style_of(self, kind: str) -> dict:
        return self.theme.style(kind)

    def _objects(self, kind: str) -> dict:
        return pbir.styled(self._style_of(kind).get("objects") or {})

    def _grid_objects(self) -> dict:
        themed = (self.theme.power_bi_theme().get("visualStyles") or {}).get("tableEx", {}).get("*", {})
        objects = {
            kind: [{"properties": self._theme_properties(properties)} for properties in themed[kind]]
            for kind in ("columnHeaders", "values", "grid")
            if isinstance(themed.get(kind), list)
        }
        for kind, entries in self._objects("grid").items():
            pbir.merge_entries(objects, kind, entries)
        return objects

    @staticmethod
    def _theme_properties(node):
        if isinstance(node, dict):
            if set(node) == {"solid"} and isinstance(node["solid"], dict) and set(node["solid"]) == {"color"}:
                return pbir.solid(node["solid"]["color"])
            return {key: value if key == "selector" else VisualFactory._theme_properties(value) for key, value in node.items()}
        if isinstance(node, list):
            return [VisualFactory._theme_properties(value) for value in node]
        return pbir.literal(node)

    def _container(self, kind: str = "container", title: str | None = None) -> dict:
        section = self._style_of(kind)
        raw = (section.get("container") if kind != "container" else section) or {}
        out = pbir.styled(raw)
        if title is not None and kind != "container" and "subTitle" not in raw and "subTitle" in (self._style_of("container") or {}):
            out["subTitle"] = pbir.styled(self._style_of("container")["subTitle"])
        if title is not None:
            shown = bool(title) and bool(self.rule("behaviour")["visual_titles"])
            pbir.properties(out, "title").update({"show": pbir.literal(shown)} | ({"text": pbir.literal(title)} if shown else {}))
        return out

    def text_line(self, text: str, run: str) -> dict:
        style = self._style_of("text_runs")[run]
        aligned = {"horizontalTextAlignment": style["alignment"]} if style.get("alignment") else {}
        container = self._container("page_title")
        pbir.properties(container, "padding").update({side: pbir.literal(0) for side in ("top", "bottom", "left", "right")})
        return {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": [{"textRuns": [pbir.run(text, style)], **aligned}]}}]},
            "visualContainerObjects": container,
        }

    def text_points(self, run: str) -> float:
        return pbir.points(str(self._style_of("text_runs")[run]["fontSize"]))

    def logo(self, name: str) -> dict:
        section = self._style_of("logo")
        return {
            "visualType": "image",
            "objects": {
                "general": [{"properties": {"imageUrl": pbir.resource(name)}}],
                "imageScaling": [{"properties": {"imageScalingType": pbir.literal(str(section["scaling"]))}}],
            },
            "visualContainerObjects": self._container("logo"),
        }

    def company(self, text: str) -> dict:
        runs = self._style_of("text_runs")
        return {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": [{"textRuns": [pbir.run(text, runs["company"])]}]}}]},
            "visualContainerObjects": self._container("page_title"),
        }

    def banner(self, spec: dict) -> dict:
        objects = self._objects("banner")
        if spec.get("color"):
            pbir.properties(objects, "value")["fontColor"] = pbir.measure_color(self.fields.ref(spec["color"]).field())
        return {
            "visualType": "cardVisual",
            "query": {"queryState": {"Data": {"projections": [self.fields.ref(spec["measure"]).projection()]}}},
            "objects": objects,
            "visualContainerObjects": self._container("banner"),
        }

    def _slicer_words(self, text: str):
        rule = self.rule("slicers")
        words = "|".join(re.escape(w) for w in rule["modes"])
        match = re.match(r"^(.*?\])\s*(" + words + r")?\s*(?:\"(.*?)\")?\s*(?:=\s*(.+?))?\s*$", str(text).strip(), re.I)
        if not match:
            raise SpecError(f"slicer '{text}': use 'Table[Column] [{'|'.join(rule['modes'])}] [\"Label\"] [= default]'")
        return rule, match, self.fields.ref(match.group(1))

    def slicer_caption(self, text: str) -> str:
        _, match, ref = self._slicer_words(text)
        return match.group(3) or ref.prop

    def _mode_fits(self, rule: dict, mode: str, field_type: str) -> bool:
        chosen = rule["modes"].get(mode.lower())
        native = str((chosen.get("mode", "") if isinstance(chosen, dict) else chosen) or "").lower()
        return chosen is not None and not (native in RANGE_MODES and field_type == "text") and not (native in RELATIVE_MODES and field_type != "date")

    def slicer(self, text: str, filter_name: str = "", override: dict | None = None) -> tuple[dict, list[dict]]:
        rule, match, ref = self._slicer_words(text)
        override = override or {}
        field_type = "date" if ref.type == "dateTime" else "number" if ref.type in ("int64", "double", "decimal") else "text"
        usual = rule["date"] if ref.type == "dateTime" else rule["default"]
        held = override.get("mode")
        if (override.get("field_type") and override["field_type"] != field_type) or (held and not self._mode_fits(rule, held, field_type)):
            override, held = {}, None
        mode = (match.group(2) or held or usual).lower()
        if mode not in rule["modes"]:
            raise SpecError(f"slicer '{text}': mode '{mode}' is not one of {', '.join(rule['modes'])}")
        if held and held != mode:
            override = {}
        chosen = rule["modes"][mode]
        styled = chosen if isinstance(chosen, dict) else {"mode": chosen}
        native = str(styled.get("mode", "")).lower()
        if native in RANGE_MODES and field_type == "text":
            raise SpecError(f"slicer '{text}': mode '{mode}' needs a date or numeric column; choose a compatible field or a categorical slicer mode")
        if native in RELATIVE_MODES and field_type != "date":
            raise SpecError(f"slicer '{text}': mode '{mode}' needs a date column; choose a compatible field or another slicer mode")
        label = match.group(3) or ref.prop
        if "visual" in styled:
            objects, container = {}, pbir.styled(fill(styled.get("container") or {}, self.theme.values()))
            pbir.properties(container, "title").update(show=pbir.literal(True), text=pbir.literal(label))
        else:
            objects, container = {"data": [{"properties": {"mode": pbir.literal(styled["mode"])}}], **self._objects("slicer")}, self._container("slicer")
        for key, entries in pbir.styled(fill(styled.get("objects") or {}, self.theme.values())).items():
            pbir.merge_entries(objects, key, entries)
        for key, entries in pbir.styled(fill(override.get("objects") or {}, self.theme.values())).items():
            pbir.merge_entries(objects, key, entries)
        for key, entries in pbir.panel_container(fill(override.get("container") or {}, self.theme.values())).items():
            pbir.merge_entries(container, key, entries)
        if "visual" not in styled:
            pbir.properties(objects, "header")["text"] = pbir.literal(label)
        filters = [self.fields.filter(f"{match.group(1)} = {match.group(4)}", filter_name or "default")] if match.group(4) else []
        visual = {"visualType": styled.get("visual", "slicer")}
        sync = self.rule("behaviour")["slicers_sync"]
        if sync["enabled"]:
            group = re.sub(r"[^A-Za-z0-9]+", "_", f"sync_{ref.entity}_{ref.prop}")
            visual["syncGroup"] = {"groupName": group, "fieldChanges": bool(sync["field_changes"]), "filterChanges": bool(sync["filter_changes"])}
        visual |= {
            "query": {"queryState": {"Values": {"projections": [ref.projection()]}}},
            "objects": objects,
            "visualContainerObjects": container,
        }
        return visual, filters

    def slicer_height(self, visual: dict) -> int | None:
        objects, fit = visual.get("objects", {}), self.theme.fit
        if visual.get("visualType") != "slicer" or _stated(objects, "data", "mode") != "Dropdown":
            return None
        header = _stated(objects, "header", "textSize") if _stated(objects, "header", "show") is not False else 0
        items = _stated(objects, "items", "textSize")
        if not isinstance(header, (int, float)) or not isinstance(items, (int, float)):
            return None
        padding = sum(v for side in ("top", "bottom") if isinstance(v := _stated(visual.get("visualContainerObjects", {}), "padding", side), (int, float)))
        return round(padding + fit["pt_px"] * (header * fit["slicer_header_em"] + items * fit["slicer_input_em"]))

    def headline(self, measure: str) -> dict:
        ref = self.fields.ref(measure)
        if ref.kind != "Measure":
            raise SpecError(f"headline '{measure}': name a text measure")
        return {
            "visualType": "cardVisual",
            "query": {"queryState": {"Data": {"projections": [ref.projection()]}}},
            "objects": self._objects("headline"),
            "visualContainerObjects": self._container("headline"),
        }

    def card(self, item, width: int, override: dict | None = None) -> dict:
        t = self.theme
        override = fill(override or {}, t.values())
        spec = dict(item) if isinstance(item, dict) else {item: None}
        extras, trend = spec.pop("with", None), spec.pop("trend", None)
        if override and (extras or trend):
            raise SpecError("a staged figure design holds its reviewed value and label; `with` references and `trend` need a design with those areas")
        text, label = next(iter(spec.items()))
        ref, shown = self.fields.card(text)
        caption = label or shown or ref.prop
        if override.get("label_text"):
            caption = pbir.run(caption, override["label_text"])["value"]
        fits = pbir.label_chars(width, self._card_points(override, "label", "card_label"), t.fit)
        if self._card_properties(override, "label").get("show", True) and self.rule("limits")["label_fit"] and len(caption) > fits:
            raise SpecError(
                f"card '{caption}': the label is {len(caption)} characters and the card fits about {fits} on one line; "
                "shorten it, the date basis belongs in the visual titles"
            )
        units, precision = pbir.display_units(
            self.fields.sample(ref, t.fit["samples"], t.fit["units"]), width, self._card_points(override, "value", "card_value"), t.fit
        )
        objects = self._objects("card")
        value = pbir.properties(objects, "value")
        value["labelDisplayUnits"] = pbir.literal(units)
        if precision is not None:
            value["labelPrecision"] = pbir.literal(precision)
        if extras:
            objects |= self._reference_labels(caption, f"{ref.entity}.{ref.prop}", field_list(extras))
        query = {"Data": {"projections": [ref.projection(caption if override.get("label_text") else label or shown)]}}
        if trend:
            axis = self.fields.ref(str(trend))
            if axis.kind != "Column":
                raise SpecError(f"card '{caption}': trend needs a column such as Date[Month Start]")
            query["TrendVisualCategory"] = {"projections": [axis.projection()]}
            objects |= self._objects("trend")
        for key, entries in pbir.styled(override.get("objects") or {}).items():
            pbir.merge_entries(objects, key, entries)
        container = self._container("card")
        for key, entries in pbir.panel_container(override.get("container") or {}).items():
            pbir.merge_entries(container, key, entries)
        return {
            "visualType": "cardVisual",
            "query": {"queryState": query, "sortDefinition": {"sort": [{"field": axis.field(), "direction": "Ascending"}]}} if trend else {"queryState": query},
            "objects": objects,
            "visualContainerObjects": container,
        }

    def _card_points(self, override: dict, role: str, fallback: str) -> float:
        size = self._card_properties(override, role).get("fontSize", self.theme.font(fallback))
        return pbir.points(str(size))

    @staticmethod
    def _card_properties(override: dict, role: str) -> dict:
        properties = {}
        for selector in (None, {"id": "default"}):
            for entry in (override.get("objects") or {}).get(role, []):
                if entry.get("selector") == selector:
                    properties.update(entry.get("properties", {}))
        return properties

    def strip(self, items: list, width: int) -> dict:
        t = self.theme
        low, high = int(self.rule("limits")["strip_min"]), int(self.rule("limits")["strip_max"])
        if not low <= len(items) <= high:
            raise SpecError(f"strip: {len(items)} values; a strip holds {low} to {high} related figures")
        projections, each = [], width // len(items)
        for item in items:
            text, label = next(iter(item.items())) if isinstance(item, dict) else (item, None)
            ref, shown = self.fields.card(text)
            caption, fits = label or shown or ref.prop, pbir.label_chars(each, float(t.font("card_label")), t.fit)
            if self.rule("limits")["label_fit"] and len(caption) > fits:
                raise SpecError(f"strip '{caption}': the label is {len(caption)} characters and its callout fits about {fits}; shorten it")
            projections.append(ref.projection(label or shown))
        return {
            "visualType": "cardVisual",
            "query": {"queryState": {"Data": {"projections": projections}}},
            "objects": self._objects("strip"),
            "visualContainerObjects": self._container("strip"),
        }

    def _reference_labels(self, caption: str, query_ref: str, extras: list) -> dict:
        most = int(self.rule("limits")["reference_labels"])
        if len(extras) > most:
            raise SpecError(f"card '{caption}': {len(extras)} reference labels; a card fits {most}")
        labels, titles, details = [], [], []
        for i, entry in enumerate(extras):
            spec = dict(entry) if isinstance(entry, dict) else {entry: None}
            detail = spec.pop("detail", None)
            text, title = next(iter(spec.items()))
            ref = self.fields.ref(str(text))
            if ref.kind != "Measure":
                raise SpecError(f"card '{caption}': reference label '{text}' must be a measure")
            key = {"metadata": query_ref, "id": pbir.stable_id("field", query_ref, str(text))}
            wild = {"data": [{"dataViewWildcard": {"matchingOption": 0}}]}
            labels.append({"properties": {"value": {"expr": ref.field()}}, "selector": key | wild | {"order": i}})
            title_props = {"show": pbir.literal(True), "titleContentType": pbir.literal("custom"), "titleText": pbir.literal(title or str(text))}
            titles.append({"properties": title_props, "selector": key})
            if detail:
                detail_ref = self.fields.ref(str(detail))
                details.append({"properties": {"detailValue": {"expr": detail_ref.field()}}, "selector": key | wild})
        objects = {"referenceLabel": labels, "referenceLabelTitle": titles, **self._objects("reference_labels")}
        if details:
            objects["referenceLabelDetail"] = details
        return objects

    def button(self, text: str, link: dict, tooltip: str, active: bool = False) -> dict:
        visual = self.face(text, active)
        visual["visualContainerObjects"]["visualLink"] = [{"properties": {"show": pbir.literal(True), "tooltip": pbir.literal(tooltip)} | link}]
        return visual

    def face(self, text: str, active: bool = False) -> dict:
        objects = self._objects("button_active" if active else "button")
        for entry in objects.get("text", []):
            if "selector" in entry:
                entry["properties"]["text"] = pbir.literal(text)
        return {
            "visualType": "actionButton",
            "query": {"queryState": {}},
            "objects": objects,
            "visualContainerObjects": self._container("button_active" if active else "button"),
            "drillFilterOtherVisuals": bool(self.rule("behaviour")["buttons_filter_other_visuals"]),
        }

    def control(self, item: dict, link: dict | None = None) -> dict:
        style = fill({key: item[key] for key in ("objects", "container", "label_style")}, self.theme.values())
        container = pbir.styled(style["container"])
        if item["kind"] == "text":
            run = {key: value for key, value in style["label_style"].items() if key != "alignment"}
            paragraph = {"textRuns": [pbir.run(item["label"], run)], "horizontalTextAlignment": style["label_style"].get("alignment", "left")}
            return {
                "visualType": "textbox",
                "objects": {"general": [{"properties": {"paragraphs": [paragraph]}}]},
                "visualContainerObjects": container,
            }
        objects = pbir.styled(style["objects"])
        for source, written in zip(style["objects"].get("shape", []), objects.get("shape", []), strict=True):
            for key in ("rectangleRoundedCurve", "roundEdge"):
                if key in source.get("properties", {}):
                    value = source["properties"][key]
                    if type(value) is not int or value < 0:
                        raise SpecError(f"control shape {key} must be a whole number, zero or above")
                    written["properties"][key] = {"expr": {"Literal": {"Value": f"{value}L"}}}
        if item["label"] is not None:
            caption = pbir.run(item["label"], {key: value for key, value in style["label_style"].items() if key != "alignment"})["value"]
            for entry in objects.get("text", []):
                entry.setdefault("properties", {})["text"] = pbir.literal(caption)
        container["visualLink"] = [{"properties": {"show": pbir.literal(link is not None), **(link or {})}}]
        return {
            "visualType": "actionButton",
            "query": {"queryState": {}},
            "objects": objects,
            "visualContainerObjects": container,
            "drillFilterOtherVisuals": False,
        }

    def band(self, colour: str) -> dict:
        objects = self._objects("band")
        entry = next((e for e in objects.get("fill", []) if e.get("selector") == {"id": "default"}), None)
        if entry is None:
            entry = {"properties": {}, "selector": {"id": "default"}}
            objects.setdefault("fill", []).append(entry)
        entry.setdefault("properties", {})["fillColor"] = pbir.solid(colour)
        return {"visualType": "shape", "query": {"queryState": {}}, "objects": objects, "visualContainerObjects": self._container("band")}

    def page_button(self, text: str, link: dict | None = None, tooltip: str = "", active: bool = False) -> dict:
        shown = "selected" if active else "default"
        raw = {"icon": (self._style_of("button").get("objects") or {}).get("icon", [])}
        for key, entries in (self._style_of("navigation").get("objects") or {}).items():
            kept = []
            for entry in entries:
                state = (entry.get("selector") or {}).get("id")
                if state is None or (state == "hover" and not active):
                    kept.append(entry)
                elif state == shown:
                    kept += [{**entry, "selector": {"id": name}} for name in (("default", "hover") if active else ("default",))]
            raw[key] = kept
        objects = pbir.styled(raw)
        for entry in objects.get("text", []):
            if "selector" in entry:
                entry["properties"]["text"] = pbir.literal(text)
        container = self._container("button")
        if link:
            container["visualLink"] = [{"properties": {"show": pbir.literal(True), "tooltip": pbir.literal(tooltip)} | link}]
        return {
            "visualType": "actionButton",
            "query": {"queryState": {}},
            "objects": objects,
            "visualContainerObjects": container,
            "drillFilterOtherVisuals": bool(self.rule("behaviour")["buttons_filter_other_visuals"]),
        }

    def _navigator(self) -> tuple[dict, str | None, int | None]:
        raw = deepcopy(self._style_of("navigation").get("objects") or {})
        grid = next((entry["properties"] for entry in raw.get("layout", []) if "selector" not in entry), {})
        along = next((key for key in ("rowCount", "columnCount") if isinstance(grid.get(key), int) and grid[key] > 0), None)
        return raw, along, grid.pop(along) if along else None

    def navigation_room(self, box, pages: int):
        raw, along, cells = self._navigator()
        if cells is None or pages >= cells:
            return box
        gap = next((entry["properties"].get("cellPadding", 0) for entry in raw.get("layout", []) if "selector" not in entry), 0)
        whole = box.height if along == "rowCount" else box.width
        used = pages * ((whole + gap) // cells - gap) + (pages - 1) * gap
        return type(box)(box.x, box.y, box.width, used) if along == "rowCount" else type(box)(box.x, box.y, used, box.height)

    def navigation(self, box) -> dict:
        objects = pbir.styled(self._navigator()[0])
        return {
            "visualType": "pageNavigator",
            "query": {"queryState": {}},
            "objects": objects,
            "visualContainerObjects": self._container("navigation"),
        }

    def text(self, text: str, body: str | None = None) -> dict:
        title = text if body is not None else None
        return {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": pbir.paragraphs(self._style_of("text_runs"), body if body is not None else text)}}]},
            "visualContainerObjects": self._container("text", title),
        }

    def _fits(self, kind: str, held: dict) -> bool:
        entry = self.registry.get(kind)
        if not held:
            return True
        if entry is None:
            return False
        identity = held.get("visual")
        return held.get("kind") == entry["style"] and (not identity or (identity in self.registry and self.registry[identity]["visual"] == entry["visual"]))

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
            raise SpecError(f"{kind} '{spec[kind]}': {'; '.join(problems)}")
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
            raise SpecError(f"{kind} '{spec[kind]}': {unknown[0]}; allowed {sorted(allowed - {kind})}")
        refs: dict[str, list[tuple[Ref, str | None]]] = {}
        for key, role in entry["roles"].items():
            if key in spec:
                refs.setdefault(role, []).extend(self.fields.labelled(v) for v in field_list(spec[key]))
        if not refs:
            raise SpecError(f"{kind} '{spec[kind]}' has no fields; use {', '.join(entry['roles'])}")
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

    def _complete_databar_colors(self, objects: dict) -> None:
        bars = [entry["properties"]["dataBars"] for entry in objects.get("columnFormatting", []) if "dataBars" in entry["properties"]]
        if not bars:
            return
        fills = {"positiveColor": pbir.solid("maxColor"), "negativeColor": pbir.solid("minColor"), "axisColor": pbir.solid("foreground")}
        for entry in self._objects("databars").get("columnFormatting", []):
            if not entry.get("selector"):
                configured = entry["properties"].get("dataBars", {})
                fills.update({key: configured[key] for key in fills if key in configured})
        for bar in bars:
            for key, value in fills.items():
                bar.setdefault(key, value)

    def _scoped_databars(self, objects: dict, refs: list[Ref], chosen: list[dict], kind: str, title: str) -> None:
        for column in chosen:
            index = column["index"]
            if index >= len(refs):
                raise SpecError(
                    f"{kind} '{title}': staged data bars target column {index}, but the visual has {len(refs)} value fields; supply compatible fields"
                )
            ref = refs[index]
            if ref.type not in ("int64", "double", "decimal"):
                raise SpecError(f"{kind} '{title}': staged data-bar column {index} requires a numeric field; {ref.entity}[{ref.prop}] is {ref.type}")
            properties = {
                "dataBars": {
                    "positiveColor": {"solid": column["positive"]},
                    **({"negativeColor": {"solid": column["negative"]}} if column["negative"] is not None else {}),
                    **({"axisColor": {"solid": column["axis"]}} if column["axis"] is not None else {}),
                    "hideText": column["hide_text"],
                    "reverseDirection": column["reverse"],
                }
            }
            pbir.merge_entries(
                objects,
                "columnFormatting",
                [{"properties": pbir.styled(properties), "selector": {"metadata": f"{ref.entity}.{ref.prop}"}}],
            )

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
            raise SpecError(f"visual {spec} needs exactly one type key: {', '.join(sorted(self.kinds()))}")
        return kinds[0]

    def _sort(self, text: str) -> dict:
        match = _SORT.match(str(text).strip())
        direction = "Descending" if (match.group(2) or "").lower() == "desc" else "Ascending"
        return {"sort": [{"field": self.fields.ref(match.group(1)).field(), "direction": direction}], "isDefaultSort": True}

    def _style(
        self,
        entry: dict,
        spec: dict,
        refs: dict[str, list[Ref]],
        gradient: bool | None = None,
        override: dict | None = None,
        colours: list[str] | None = None,
    ) -> dict:
        for option in ("heatmap", "databars"):
            if option in spec and not isinstance(spec[option], bool):
                raise SpecError(f"{entry['visual']} '{spec.get('matrix', spec.get('table', ''))}': `{option}` is true or false")
        if entry["style"] == "grid":
            objects = self._grid_objects()
            for key, entries in pbir.styled(override or {}).items():
                pbir.merge_entries(objects, key, entries)
            if spec.get("heatmap"):
                numeric = [ref for ref in refs.get("Values", []) if ref.type in ("int64", "double", "decimal")]
                if not numeric:
                    raise SpecError(f"{entry['visual']} '{spec.get('matrix', spec.get('table', ''))}': heatmap needs a numeric value field")
                heat = self._style_of("heatmap")
                extra = pbir.styled(heat.get("objects") or {})
                typography_keys = {"fontFamily", "fontSize", "bold", "italic", "underline", "horizontalAlignment", "verticalAlignment"}
                typography = {
                    key: value
                    for item in objects.get("values", [])
                    if not item.get("selector")
                    for key, value in item.get("properties", {}).items()
                    if key in typography_keys
                }
                if not extra.get("values"):
                    extra["values"] = [{"properties": {}}]
                for item in extra["values"]:
                    properties = item.setdefault("properties", {})
                    item["properties"] = {key: value for key, value in properties.items() if key not in typography_keys} | typography
                for key, entries in extra.items():
                    for ref in numeric:
                        query_ref = f"{ref.entity}.{ref.prop}"
                        driver = ref.field() if ref.kind == "Measure" else {"SelectRef": {"ExpressionName": query_ref}}
                        scoped = [
                            {
                                **item,
                                "properties": {
                                    **item.get("properties", {}),
                                    **({"backColor": pbir.gradient(heat["low"], heat["high"], heat["nulls"], driver)} if key == "values" else {}),
                                },
                                "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": query_ref},
                            }
                            for item in entries
                        ]
                        pbir.merge_entries(objects, key, scoped)
            if spec.get("databars"):
                numeric = [ref for ref in refs.get("Values", []) if ref.type in ("int64", "double", "decimal")]
                numeric = [ref for ref in numeric if ref.kind == "Measure"] or numeric
                if not numeric:
                    raise SpecError(f"{entry['visual']} '{spec.get('matrix', spec.get('table', ''))}': databars need a numeric value field")
                bars = pbir.styled(self._style_of("databars").get("objects") or {})
                for key, entries in bars.items():
                    for ref in numeric:
                        objects[key] = [*objects.get(key, []), *({**e, "selector": {"metadata": f"{ref.entity}.{ref.prop}"}} for e in entries)]
            return objects
        if entry["style"] != "chart":
            return {}
        labels = spec.get("labels")
        if labels is None:
            labels = self._labels_by_default(entry, refs)
        objects = self._objects("chart")
        pbir.merge_entries(objects, "labels", [{"properties": {"show": pbir.literal(bool(labels))}}])
        if entry.get("axis"):
            pbir.merge_entries(objects, "valueAxis", [{"properties": {"show": pbir.literal(not labels)}}])
            chart = self._style_of("chart")
            wanted = (self.rule("behaviour")["charts_value_gradient"] if gradient is None else gradient) and chart.get("low") and chart.get("high")
            if wanted and (labels or gradient is True) and len(refs.get("Y", [])) == 1 and refs["Y"][0].kind == "Measure":
                low, high = (colours[0], colours[-1]) if colours else (chart["low"], chart["high"])
                fill = pbir.gradient(low, high, chart["nulls"], refs["Y"][0].field())
                objects["dataPoint"] = [{"properties": {"fill": fill}, "selector": {"data": [{"dataViewWildcard": {"matchingOption": 0}}]}}]
        return objects

    def _labels_by_default(self, entry: dict, refs: dict[str, list[Ref]]) -> bool:
        rule = self.rule("labels")
        if entry.get("labels") is False:
            return False
        if entry.get("labels") is True:
            return True
        if "Series" in refs:
            return bool(rule["series"])
        if len(refs.get("Y", [])) > 1:
            return bool(rule["several_measures"])
        if any(self.fields.is_time(r) for r in refs.get("Category", [])):
            return bool(rule["time_category"])
        return bool(rule["default"])
