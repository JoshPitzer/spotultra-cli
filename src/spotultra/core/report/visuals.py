import re

from ...errors import SpecError
from .. import specyaml
from . import cost, pbir
from .fields import Fields, Ref, field_list
from .theme import COMMON_KEYS, Theme, fill

_SORT = re.compile(r"^(.*?)(?:\s+(asc|desc))?$", re.I)


class VisualFactory:
    def __init__(self, theme: Theme, fields: Fields, registry: dict[str, dict], rules: dict | None = None):
        self.theme, self.fields, self.registry, self.rules = theme, fields, registry, rules or {}
        self.notes: list[str] = []

    def kinds(self) -> set[str]:
        return set(self.registry) | {"text"}

    def rule(self, section: str) -> dict:
        value = self.rules.get(section)
        if not isinstance(value, dict):
            raise SpecError(f"rules.yaml has no `{section}` section")
        return value

    def _style_of(self, kind: str) -> dict:
        return self.theme.style(kind)

    def _objects(self, kind: str) -> dict:
        return pbir.styled(self._style_of(kind).get("objects") or {})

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

    def title_block(self, title: str, subtitle: str | None) -> dict:
        runs = self._style_of("text_runs")
        paragraphs = [{"textRuns": [pbir.run(title, runs["page_title"])]}]
        if subtitle:
            paragraphs.append({"textRuns": [pbir.run(subtitle, runs["page_subtitle"])]})
        return {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": paragraphs}}]},
            "visualContainerObjects": self._container("page_title"),
        }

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

    def slicer(self, text: str, filter_name: str = "") -> tuple[dict, list[dict]]:
        rule = self.rule("slicers")
        words = "|".join(re.escape(w) for w in rule["modes"])
        match = re.match(r"^(.*?\])\s*(" + words + r")?\s*(?:\"(.*?)\")?\s*(?:=\s*(.+?))?\s*$", str(text).strip(), re.I)
        if not match:
            raise SpecError(f"slicer '{text}': use 'Table[Column] [{'|'.join(rule['modes'])}] [\"Label\"] [= default]'")
        ref = self.fields.ref(match.group(1))
        mode = (match.group(2) or (rule["date"] if ref.type == "dateTime" else rule["default"])).lower()
        chosen = rule["modes"][mode]
        styled = chosen if isinstance(chosen, dict) else {"mode": chosen}
        label = match.group(3) or ref.prop
        if "visual" in styled:
            objects, container = {}, pbir.styled(fill(styled.get("container") or {}, self.theme.values()))
            pbir.properties(container, "title").update(show=pbir.literal(True), text=pbir.literal(label))
        else:
            objects, container = {"data": [{"properties": {"mode": pbir.literal(styled["mode"])}}], **self._objects("slicer")}, self._container("slicer")
        for key, entries in pbir.styled(fill(styled.get("objects") or {}, self.theme.values())).items():
            pbir.merge_entries(objects, key, entries)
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

    def card(self, item, width: int) -> dict:
        t = self.theme
        spec = dict(item) if isinstance(item, dict) else {item: None}
        extras, trend = spec.pop("with", None), spec.pop("trend", None)
        text, label = next(iter(spec.items()))
        ref, shown = self.fields.card(text)
        caption, fits = label or shown or ref.prop, pbir.label_chars(width, float(t.font("card_label")), t.fit)
        if self.rule("limits")["label_fit"] and len(caption) > fits:
            raise SpecError(
                f"card '{caption}': the label is {len(caption)} characters and the card fits about {fits} on one line; "
                "shorten it, the date basis belongs in the visual titles"
            )
        units, precision = pbir.display_units(self.fields.sample(ref, t.fit["samples"], t.fit["units"]), width, float(t.font("card_value")), t.fit)
        objects = self._objects("card")
        value = pbir.properties(objects, "value")
        value["labelDisplayUnits"] = pbir.literal(units)
        if precision is not None:
            value["labelPrecision"] = pbir.literal(precision)
        if extras:
            objects |= self._reference_labels(caption, f"{ref.entity}.{ref.prop}", field_list(extras))
        query = {"Data": {"projections": [ref.projection(label or shown)]}}
        if trend:
            axis = self.fields.ref(str(trend))
            if axis.kind != "Column":
                raise SpecError(f"card '{caption}': trend needs a column such as Date[Month Start]")
            query["TrendVisualCategory"] = {"projections": [axis.projection()]}
            objects |= self._objects("trend")
        return {
            "visualType": "cardVisual",
            "query": {"queryState": query, "sortDefinition": {"sort": [{"field": axis.field(), "direction": "Ascending"}]}} if trend else {"queryState": query},
            "objects": objects,
            "visualContainerObjects": self._container("card"),
        }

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

    def navigation(self) -> dict:
        return {
            "visualType": "pageNavigator",
            "query": {"queryState": {}},
            "objects": self._objects("navigation"),
            "visualContainerObjects": self._container("navigation"),
        }

    def text(self, text: str, body: str | None = None) -> dict:
        title = text if body is not None else None
        return {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": pbir.paragraphs(self._style_of("text_runs"), body if body is not None else text)}}]},
            "visualContainerObjects": self._container("text", title),
        }

    def data_visual(self, spec: dict, filter_prefix: str, hover: list[Ref] = (), tooltip_page: str | None = None) -> tuple[dict, list[dict], bool]:
        kind = self._kind(spec)
        if kind == "text":
            unknown = specyaml.unknown_keys(spec, {"text", "body", "width"})
            if unknown:
                raise SpecError(f"text '{spec['text']}': {unknown[0]}; allowed body, width")
            return self.text(str(spec["text"]), None if spec.get("body") is None else str(spec["body"])), [], False
        entry = self.registry[kind]
        allowed = {kind, *entry["roles"], *COMMON_KEYS, *(entry.get("options") or [])}
        unknown = specyaml.unknown_keys(spec, allowed)
        if unknown:
            raise SpecError(f"{kind} '{spec[kind]}': {unknown[0]}; allowed {sorted(allowed - {kind})}")
        refs: dict[str, list[tuple[Ref, str | None]]] = {}
        for key, role in entry["roles"].items():
            if key in spec:
                refs.setdefault(role, []).extend(self.fields.labelled(v) for v in field_list(spec[key]))
        if not refs:
            raise SpecError(f"{kind} '{spec[kind]}' has no fields; use {', '.join(entry['roles'])}")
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
        visual["objects"] = self._style(entry, spec, bare)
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
        filters = [self.fields.filter(f, f"{filter_prefix}_f{i}") for i, f in enumerate(field_list(spec.get("filters") or []))]
        if spec.get("top") is not None:
            filters.append(self._top(kind, spec, bare, f"{filter_prefix}_top"))
        return visual, filters, True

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

    def _style(self, entry: dict, spec: dict, refs: dict[str, list[Ref]]) -> dict:
        for option in ("heatmap", "databars"):
            if option in spec and not isinstance(spec[option], bool):
                raise SpecError(f"{entry['visual']} '{spec.get('matrix', spec.get('table', ''))}': `{option}` is true or false")
        if entry["style"] == "grid":
            objects = self._objects("grid")
            if spec.get("heatmap"):
                if not refs.get("Values"):
                    raise SpecError(f"{entry['visual']} '{spec.get('matrix', spec.get('table', ''))}': heatmap needs values")
                first = refs["Values"][0]
                heat = self._style_of("heatmap")
                extra = pbir.styled(heat.get("objects") or {})
                values = extra.setdefault("values", [{"properties": {}}])[0]
                values["properties"]["backColor"] = pbir.gradient(heat["low"], heat["high"], heat["nulls"], first.field())
                values["selector"] = {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": f"{first.entity}.{first.prop}"}
                for key, entries in extra.items():
                    objects[key] = [*objects.get(key, []), *entries]
            if spec.get("databars"):
                measures = [r for r in refs.get("Values", []) if r.kind == "Measure"]
                if not measures:
                    raise SpecError(f"{entry['visual']} '{spec.get('matrix', spec.get('table', ''))}': databars need a measure among the values")
                bars = pbir.styled(self._style_of("databars").get("objects") or {})
                for key, entries in bars.items():
                    for ref in measures:
                        objects[key] = [*objects.get(key, []), *({**e, "selector": {"metadata": f"{ref.entity}.{ref.prop}"}} for e in entries)]
            return objects
        if entry["style"] != "chart":
            return {}
        labels = spec.get("labels")
        if labels is None:
            labels = self._labels_by_default(entry, refs)
        objects = self._objects("chart")
        objects["labels"] = [*objects.get("labels", []), {"properties": {"show": pbir.literal(bool(labels))}}]
        if entry.get("axis"):
            objects["valueAxis"] = [*objects.get("valueAxis", []), {"properties": {"show": pbir.literal(not labels)}}]
            chart = self._style_of("chart")
            wanted = self.rule("behaviour")["charts_value_gradient"] and chart.get("low") and chart.get("high")
            if wanted and labels and len(refs.get("Y", [])) == 1 and refs["Y"][0].kind == "Measure":
                fill = pbir.gradient(chart["low"], chart["high"], chart["nulls"], refs["Y"][0].field())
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
