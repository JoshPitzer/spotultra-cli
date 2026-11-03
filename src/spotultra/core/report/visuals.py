import re

from ...errors import SpecError
from .. import specyaml
from . import cost, pbir
from .fields import Fields, Ref, field_list
from .theme import Theme

_SLICER = re.compile(r"^(.*?\])\s*(between|dropdown|list)?\s*(?:\"(.*?)\")?\s*(?:=\s*(.+?))?\s*$", re.I)
_SORT = re.compile(r"^(.*?)(?:\s+(asc|desc))?$", re.I)
_SLICER_MODES = {"between": "Between", "dropdown": "Dropdown", "list": "Basic"}
_COMMON_KEYS = {"sort", "filters", "width", "labels", "top", "reference"}
_STATE = {"id": "default"}
_HOVER = {"id": "hover"}


class VisualFactory:
    def __init__(self, theme: Theme, fields: Fields, registry: dict[str, dict], rules: dict | None = None):
        self.theme, self.fields, self.registry, self.rules = theme, fields, registry, rules or {}
        self.notes: list[str] = []

    def kinds(self) -> set[str]:
        return set(self.registry) | {"text"}

    def title_block(self, title: str, subtitle: str | None) -> dict:
        t = self.theme
        paragraphs = [{"textRuns": [pbir.text_run(title, t.font("page_title"), t.color("ink"), True, t.font("family_semibold"))]}]
        if subtitle:
            paragraphs.append({"textRuns": [pbir.text_run(subtitle, t.font("subtitle"), t.color("muted"), family=t.font("family"))]})
        return {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": paragraphs}}]},
            "visualContainerObjects": pbir.container(t, None, None, False),
        }

    def banner(self, spec: dict) -> dict:
        t = self.theme
        value = {
            "fontSize": pbir.literal(t.font("banner")),
            "bold": pbir.literal(False),
            "horizontalAlignment": pbir.literal("left"),
            "textWrap": pbir.literal(False),
        }
        value["fontColor"] = pbir.measure_color(self.fields.ref(spec["color"]).field()) if spec.get("color") else pbir.solid(t.color("ink"))
        return {
            "visualType": "cardVisual",
            "query": {"queryState": {"Data": {"projections": [self.fields.ref(spec["measure"]).projection()]}}},
            "objects": {
                "value": [{"properties": value, "selector": _STATE}],
                "label": [{"properties": {"show": pbir.literal(False)}, "selector": _STATE}],
                "outline": [{"properties": {"show": pbir.literal(False)}, "selector": _STATE}],
                "padding": [{"properties": {"paddingUniform": pbir.literal(4)}, "selector": _STATE}],
            },
            "visualContainerObjects": pbir.container(t, None, "banner") | {"padding": [{"properties": pbir.padding(4, 8), "selector": _STATE}]},
        }

    def slicer(self, text: str, filter_name: str = "") -> tuple[dict, list[dict]]:
        match = _SLICER.match(str(text).strip())
        if not match:
            raise SpecError(f"slicer '{text}': use 'Table[Column] [between|dropdown|list] [\"Label\"] [= default]'")
        ref = self.fields.ref(match.group(1))
        mode = (match.group(2) or ("between" if ref.type == "dateTime" else "dropdown")).lower()
        header = {"show": pbir.literal(True), "text": pbir.literal(match.group(3) or ref.prop)}
        filters = [self.fields.filter(f"{match.group(1)} = {match.group(4)}", filter_name or "default")] if match.group(4) else []
        return {
            "visualType": "slicer",
            "syncGroup": {"groupName": re.sub(r"[^A-Za-z0-9]+", "_", f"sync_{ref.entity}_{ref.prop}"), "fieldChanges": True, "filterChanges": True},
            "query": {"queryState": {"Values": {"projections": [ref.projection()]}}},
            "objects": {"data": [{"properties": {"mode": pbir.literal(_SLICER_MODES[mode])}}], "header": [{"properties": header}]},
            "visualContainerObjects": pbir.container(self.theme) | {"padding": [{"properties": pbir.padding(4, 8)}]},
        }, filters

    def headline(self, measure: str) -> dict:
        t = self.theme
        ref = self.fields.ref(measure)
        if ref.kind != "Measure":
            raise SpecError(f"headline '{measure}': name a text measure")
        value = {
            "fontSize": pbir.literal(t.font("heading")),
            "bold": pbir.literal(False),
            "horizontalAlignment": pbir.literal("left"),
            "textWrap": pbir.literal(True),
        }
        value["fontColor"] = pbir.solid(t.color("ink"))
        return {
            "visualType": "cardVisual",
            "query": {"queryState": {"Data": {"projections": [ref.projection()]}}},
            "objects": {
                "value": [{"properties": value, "selector": _STATE}],
                "label": [{"properties": {"show": pbir.literal(False)}, "selector": _STATE}],
                "outline": [{"properties": {"show": pbir.literal(False)}, "selector": _STATE}],
                "padding": [{"properties": {"paddingUniform": pbir.literal(4)}, "selector": _STATE}],
            },
            "visualContainerObjects": pbir.container(t, None, None, border=False) | {"padding": [{"properties": pbir.padding(0, 0), "selector": _STATE}]},
        }

    def card(self, item, width: int) -> dict:
        t = self.theme
        spec = dict(item) if isinstance(item, dict) else {item: None}
        extras, trend = spec.pop("with", None), spec.pop("trend", None)
        text, label = next(iter(spec.items()))
        ref, shown = self.fields.card(text)
        caption, fits = label or shown or ref.prop, pbir.label_chars(width, float(t.font("card_label")))
        if len(caption) > fits:
            raise SpecError(
                f"card '{caption}': the label is {len(caption)} characters and the card fits about {fits} on one line; "
                "shorten it, the date basis belongs in the visual titles"
            )
        units, precision = pbir.display_units(self.fields.sample(ref), width, float(t.font("card_value")))
        value = {"fontSize": pbir.literal(t.font("card_value")), "bold": pbir.literal(True), "labelDisplayUnits": pbir.literal(units)}
        label_style = {"show": pbir.literal(True), "fontSize": pbir.literal(t.font("card_label")), "textWrap": pbir.literal(False)}
        if precision is not None:
            value["labelPrecision"] = pbir.literal(precision)
        objects = {
            "value": [{"properties": value, "selector": _STATE}],
            "label": [{"selector": _STATE, "properties": label_style}],
            "outline": [{"properties": {"show": pbir.literal(False)}, "selector": _STATE}],
            "padding": [{"properties": {"paddingUniform": pbir.literal(8)}, "selector": _STATE}],
        }
        if extras:
            objects |= self._reference_labels(caption, f"{ref.entity}.{ref.prop}", field_list(extras))
        query = {"Data": {"projections": [ref.projection(label or shown)]}}
        if trend:
            axis = self.fields.ref(str(trend))
            if axis.kind != "Column":
                raise SpecError(f"card '{caption}': trend needs a column such as Date[Month Start]")
            query["TrendVisualCategory"] = {"projections": [axis.projection()]}
            objects |= self._trend(axis)
        return {
            "visualType": "cardVisual",
            "query": {"queryState": query, "sortDefinition": {"sort": [{"field": axis.field(), "direction": "Ascending"}]}} if trend else {"queryState": query},
            "objects": objects,
            "visualContainerObjects": pbir.container(t) | {"padding": [{"properties": pbir.padding(8, 8), "selector": _STATE}]},
        }

    def strip(self, items: list, width: int) -> dict:
        t = self.theme
        if not 2 <= len(items) <= 6:
            raise SpecError(f"strip: {len(items)} values; a strip holds two to six related figures")
        projections, each = [], width // len(items)
        for item in items:
            text, label = next(iter(item.items())) if isinstance(item, dict) else (item, None)
            ref, shown = self.fields.card(text)
            caption, fits = label or shown or ref.prop, pbir.label_chars(each, float(t.font("card_label")))
            if len(caption) > fits:
                raise SpecError(f"strip '{caption}': the label is {len(caption)} characters and its callout fits about {fits}; shorten it")
            projections.append(ref.projection(label or shown))
        value = {"fontSize": pbir.literal(t.font("card_value")), "bold": pbir.literal(True), "labelDisplayUnits": pbir.literal("0")}
        label_style = {"show": pbir.literal(True), "fontSize": pbir.literal(t.font("card_label")), "textWrap": pbir.literal(False)}
        lines = {
            "style": pbir.literal("Table"),
            "customizeLines": pbir.literal(True),
            "gridlineWidth": pbir.literal(1),
            "gridlineColor": pbir.solid(t.color("border")),
            "gridlineStyle": pbir.literal("solid"),
        }
        return {
            "visualType": "cardVisual",
            "query": {"queryState": {"Data": {"projections": projections}}},
            "objects": {
                "value": [{"properties": value, "selector": _STATE}],
                "label": [{"selector": _STATE, "properties": label_style}],
                "outline": [{"properties": {"show": pbir.literal(False)}, "selector": _STATE}],
                "layout": [{"properties": lines, "selector": _STATE}],
                "cardCalloutArea": [{"properties": {"paddingUniform": pbir.literal(8)}}],
                "padding": [{"properties": {"paddingUniform": pbir.literal(8)}, "selector": _STATE}],
            },
            "visualContainerObjects": pbir.container(t) | {"padding": [{"properties": pbir.padding(8, 8), "selector": _STATE}]},
        }

    def _trend(self, axis: Ref) -> dict:
        t = self.theme
        library = {
            "show": pbir.literal(True),
            "chartType": pbir.literal("line"),
            "includePrimaryMeasure": pbir.literal(True),
            "showTooltip": pbir.literal(True),
            "legendShow": pbir.literal(False),
        }
        line = {
            "lineWidth": pbir.literal(2),
            "lineColor": pbir.solid(t.color("accent")),
            "lineShape": pbir.literal("smooth"),
            "fillArea": pbir.literal(True),
            "fillAreaTransparency": pbir.literal(85),
            "showMarkers": pbir.literal(False),
        }
        axes = {"showXAxis": pbir.literal(False), "showYAxis": pbir.literal(False)}
        return {"trendVisualLibrary": [{"properties": library}], "lineTrendVisual": [{"properties": line}], "cartesianTrendVisual": [{"properties": axes}]}

    def _reference_labels(self, caption: str, query_ref: str, extras: list) -> dict:
        if len(extras) > 3:
            raise SpecError(f"card '{caption}': {len(extras)} reference labels; a card fits three")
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
        layout = {
            "position": pbir.literal("below"),
            "arrangement": pbir.literal("columns"),
            "style": pbir.literal("sentence"),
            "horizontalAlignment": pbir.literal("center"),
        }
        divider = [{"properties": {"show": pbir.literal(False)}, "selector": _STATE}]
        objects = {"referenceLabel": labels, "referenceLabelTitle": titles, "referenceLabelLayout": [{"properties": layout}], "divider": divider}
        if details:
            objects["referenceLabelDetail"] = details
        return objects

    def button(self, text: str, link: dict, tooltip: str, active: bool = False) -> dict:
        t = self.theme
        accent, panel, ink, border = t.color("accent_dark"), t.color("panel"), t.color("ink"), t.color("border")
        fill, text_color = (accent, panel) if active else (panel, ink)
        hover_fill, hover_line = (pbir.tint(accent, 0.2), accent) if active else (pbir.tint(t.color("accent"), 0.85), t.color("accent"))
        label = {
            "fontSize": pbir.literal(t.font("button")),
            "horizontalAlignment": pbir.literal("center"),
            "text": pbir.literal(text),
            "fontColor": pbir.solid(text_color),
        }
        return {
            "visualType": "actionButton",
            "query": {"queryState": {}},
            "objects": {
                "text": [{"properties": {"show": pbir.literal(True)}}, {"properties": label, "selector": _STATE}, {"properties": label, "selector": _HOVER}],
                "icon": [
                    {"properties": {"show": pbir.literal(False)}},
                    {"properties": {"shapeType": pbir.literal("blank"), "placement": pbir.literal("left")}, "selector": _STATE},
                ],
                "fill": [
                    {"properties": {"show": pbir.literal(True)}},
                    {"properties": {"fillColor": pbir.solid(fill), "transparency": pbir.literal(0)}, "selector": _STATE},
                    {"properties": {"fillColor": pbir.solid(hover_fill), "transparency": pbir.literal(0)}, "selector": _HOVER},
                ],
                "outline": [
                    {"properties": {"show": pbir.literal(True)}},
                    {"properties": {"lineColor": pbir.solid(border), "weight": pbir.literal(1)}, "selector": _STATE},
                    {"properties": {"lineColor": pbir.solid(hover_line), "weight": pbir.literal(1)}, "selector": _HOVER},
                ],
                "shape": [
                    {"properties": {"tileShape": pbir.literal("rectangleRounded"), "roundEdge": pbir.literal(t.size("radius"))}},
                    {"properties": {"tileShape": pbir.literal("rectangleRounded")}, "selector": _STATE},
                ],
            },
            "visualContainerObjects": {
                "background": [{"properties": {"show": pbir.literal(False)}}],
                "border": [{"properties": {"show": pbir.literal(False)}}],
                "visualHeader": [{"properties": {"show": pbir.literal(False)}}],
                "visualLink": [{"properties": {"show": pbir.literal(True), "tooltip": pbir.literal(tooltip)} | link}],
            },
            "drillFilterOtherVisuals": True,
        }

    def text(self, body: str) -> dict:
        return {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": pbir.paragraphs(self.theme, body)}}]},
            "visualContainerObjects": pbir.container(self.theme),
        }

    def data_visual(self, spec: dict, filter_prefix: str, hover: list[Ref] = (), tooltip_page: str | None = None) -> tuple[dict, list[dict], bool]:
        kind = self._kind(spec)
        if kind == "text":
            return self.text(spec["text"]), [], False
        entry = self.registry[kind]
        allowed = {kind, *entry["roles"], *_COMMON_KEYS, *(entry.get("options") or [])}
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
        if entry["style"] == "chart" and hover:
            extra = [(r, None) for r in hover if r.prop not in plotted]
            if extra:
                refs["Tooltips"] = extra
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
        visual["visualContainerObjects"] = pbir.container(self.theme, spec[kind] if isinstance(spec[kind], str) else None)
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
        t = self.theme
        props = {
            "show": pbir.literal(True),
            "displayName": pbir.literal(ref.prop),
            "value": {"expr": ref.field()},
            "lineColor": pbir.solid(t.color("ink")),
            "style": pbir.literal("dashed"),
            "width": pbir.literal(1),
            "position": pbir.literal("front"),
            "dataLabelShow": pbir.literal(True),
            "dataLabelText": pbir.literal("Name"),
        }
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
        if entry["style"] == "grid":
            header = {"autoSizeColumnWidth": pbir.literal(True), "columnAdjustment": pbir.literal("growToFit"), "wordWrap": pbir.literal(True)}
            objects = {"columnHeaders": [{"properties": header}]}
            if spec.get("heatmap"):
                first = refs["Values"][0]
                objects["values"] = pbir.gradient(self.theme, first.field(), f"{first.entity}.{first.prop}")
            return objects
        if entry["style"] != "chart":
            return {}
        labels = spec.get("labels")
        if labels is None:
            labels = self._labels_by_default(entry, refs)
        objects = {"labels": [{"properties": {"show": pbir.literal(bool(labels))}}]}
        if entry.get("axis"):
            objects["valueAxis"] = [{"properties": {"show": pbir.literal(not labels)}}]
            if labels and len(refs.get("Y", [])) == 1 and refs["Y"][0].kind == "Measure":
                objects["dataPoint"] = pbir.value_gradient(self.theme, refs["Y"][0].field())
        return objects

    def _labels_by_default(self, entry: dict, refs: dict[str, list[Ref]]) -> bool:
        if entry.get("labels") is False or "Series" in refs or len(refs.get("Y", [])) > 1:
            return False
        return not any(self.fields.is_time(r) for r in refs.get("Category", []))
