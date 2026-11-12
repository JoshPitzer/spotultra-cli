from ....errors import SpecError
from .. import pbir
from ..fields import field_list
from ..theme import fill
from .base import Base


class Cards(Base):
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
