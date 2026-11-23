from ....errors import SpecError
from .. import pbir
from ..fields import field_list
from ..theme import fill
from .base import Base


class Cards(Base):
    def card(self, item, width: int, override: dict | None = None) -> dict:
        t, texts, given, vocab = self.theme, self._texts(), self._keys(), pbir.names()
        names, props, keys, query_keys, roles = vocab["objects"], vocab["properties"], vocab["visual_config"], vocab["visual_query"], vocab["visual_roles"]
        override = fill(override or {}, t.values())
        spec = dict(item) if isinstance(item, dict) else {item: None}
        extras, trend = spec.pop(given["figure_with"], None), spec.pop(given["figure_trend"], None)
        if override and (extras or trend):
            raise SpecError(texts["card_design"])
        text, label = next(iter(spec.items()))
        ref, shown = self.fields.card(text)
        caption = label or shown or ref.prop
        if override.get("label_text"):
            caption = pbir.run(caption, override["label_text"])[vocab["text_run"]["value"]]
        fits = pbir.label_chars(width, self._card_points(override, names["label"], "card_label"), t.fit)
        if self._card_properties(override, names["label"]).get(props["show"], True) and self.rule("limits")["label_fit"] and len(caption) > fits:
            raise SpecError(texts["card_label"].format(caption=caption, length=len(caption), fits=fits))
        units, precision = pbir.display_units(
            self.fields.sample(ref, t.fit["samples"], t.fit["units"]), width, self._card_points(override, names["value"], "card_value"), t.fit
        )
        objects = self._objects("card")
        value = pbir.properties(objects, names["value"])
        value[props["label_display_units"]] = pbir.literal(units)
        if precision is not None:
            value[props["label_precision"]] = pbir.literal(precision)
        if extras:
            objects |= self._reference_labels(caption, vocab["projection_values"]["query_ref"].format(entity=ref.entity, prop=ref.prop), field_list(extras))
        query = {roles["data"]: {query_keys["projections"]: [ref.projection(caption if override.get("label_text") else label or shown)]}}
        if trend:
            axis = self.fields.ref(str(trend))
            if axis.kind != vocab["query"]["column"]:
                raise SpecError(texts["card_trend"].format(caption=caption))
            query[roles["trend"]] = {query_keys["projections"]: [axis.projection()]}
            objects |= self._objects("trend")
        for key, entries in pbir.styled(override.get("objects") or {}).items():
            pbir.merge_entries(objects, key, entries)
        container = self._container("card")
        for key, entries in pbir.panel_container(override.get("container") or {}).items():
            pbir.merge_entries(container, key, entries)
        sort, order = vocab["sort_definition"], vocab["sort_definition_values"]
        return {
            keys["visual_type"]: vocab["visual_types"]["card"],
            keys["query"]: (
                {
                    query_keys["query_state"]: query,
                    query_keys["sort_definition"]: {sort["sort"]: [{sort["field"]: axis.field(), sort["direction"]: order["ascending"]}]},
                }
                if trend
                else {query_keys["query_state"]: query}
            ),
            keys["objects"]: objects,
            keys["container_objects"]: container,
        }

    def _card_points(self, override: dict, role: str, fallback: str) -> float:
        size = self._card_properties(override, role).get(pbir.names()["properties"]["font_size"], self.theme.font(fallback))
        return pbir.points(str(size))

    @staticmethod
    def _card_properties(override: dict, role: str) -> dict:
        vocab = pbir.names()
        names = vocab["objects"]
        properties = {}
        for selector in (None, {vocab["selector"]["id"]: vocab["selector_values"]["default"]}):
            for entry in (override.get("objects") or {}).get(role, []):
                if entry.get(names["selector"]) == selector:
                    properties.update(entry.get(names["properties"], {}))
        return properties

    def strip(self, items: list, width: int) -> dict:
        t, texts, vocab = self.theme, self._texts(), pbir.names()
        keys, query_keys = vocab["visual_config"], vocab["visual_query"]
        low, high = int(self.rule("limits")["strip_min"]), int(self.rule("limits")["strip_max"])
        if not low <= len(items) <= high:
            raise SpecError(texts["strip_count"].format(count=len(items), low=low, high=high))
        projections, each = [], width // len(items)
        for item in items:
            text, label = next(iter(item.items())) if isinstance(item, dict) else (item, None)
            ref, shown = self.fields.card(text)
            caption, fits = label or shown or ref.prop, pbir.label_chars(each, float(t.font("card_label")), t.fit)
            if self.rule("limits")["label_fit"] and len(caption) > fits:
                raise SpecError(texts["strip_label"].format(caption=caption, length=len(caption), fits=fits))
            projections.append(ref.projection(label or shown))
        return {
            keys["visual_type"]: vocab["visual_types"]["card"],
            keys["query"]: {query_keys["query_state"]: {vocab["visual_roles"]["data"]: {query_keys["projections"]: projections}}},
            keys["objects"]: self._objects("strip"),
            keys["container_objects"]: self._container("strip"),
        }

    def _reference_labels(self, caption: str, query_ref: str, extras: list) -> dict:
        texts, given, vocab = self._texts(), self._keys(), pbir.names()
        names, props, selector, query = vocab["objects"], vocab["properties"], vocab["selector"], vocab["query"]
        most = int(self.rule("limits")["reference_labels"])
        if len(extras) > most:
            raise SpecError(texts["reference_labels"].format(caption=caption, count=len(extras), most=most))
        labels, titles, details = [], [], []
        for i, entry in enumerate(extras):
            spec = dict(entry) if isinstance(entry, dict) else {entry: None}
            detail = spec.pop(given["reference_detail"], None)
            text, title = next(iter(spec.items()))
            ref = self.fields.ref(str(text))
            if ref.kind != query["measure"]:
                raise SpecError(texts["reference_measure"].format(caption=caption, text=text))
            key = {selector["metadata"]: query_ref, selector["id"]: pbir.stable_id(self._values()["id_prefixes"]["reference_label"], query_ref, str(text))}
            wild = {selector["data"]: [{vocab["selector_data"]["data_view_wildcard"]: {vocab["data_view_wildcard"]["matching_option"]: 0}}]}
            labels.append({names["properties"]: {props["value"]: {query["expr"]: ref.field()}}, names["selector"]: key | wild | {selector["order"]: i}})
            title_props = {
                props["show"]: pbir.literal(True),
                props["title_content_type"]: pbir.literal(vocab["title_content_type_values"]["custom"]),
                props["title_text"]: pbir.literal(title or str(text)),
            }
            titles.append({names["properties"]: title_props, names["selector"]: key})
            if detail:
                detail_ref = self.fields.ref(str(detail))
                details.append({names["properties"]: {props["detail_value"]: {query["expr"]: detail_ref.field()}}, names["selector"]: key | wild})
        objects = {names["reference_label"]: labels, names["reference_label_title"]: titles, **self._objects("reference_labels")}
        if details:
            objects[names["reference_label_detail"]] = details
        return objects
