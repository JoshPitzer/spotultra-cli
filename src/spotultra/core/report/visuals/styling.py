from .... import config, datafiles
from ....errors import SpecError
from .. import pbir
from ..fields import Ref, numeric_types
from .base import Base


def _heatmap_typography(objects, extra, props, values, properties, scope) -> None:
    typography_keys = {props[name] for name in ("font_family", "font_size", "bold", "italic", "underline", "horizontal_alignment", "vertical_alignment")}
    typography = {
        key: value for item in objects.get(values, []) if not item.get(scope) for key, value in item.get(properties, {}).items() if key in typography_keys
    }
    if not extra.get(values):
        extra[values] = [{properties: {}}]
    for item in extra[values]:
        held = item.setdefault(properties, {})
        item[properties] = {key: value for key, value in held.items() if key not in typography_keys} | typography


def _heatmap_scoped(objects, extra, numeric, heat, values, properties, props, scope, query, query_ref, selector, wildcard, matching) -> None:
    for key, entries in extra.items():
        for ref in numeric:
            field = query_ref.format(entity=ref.entity, prop=ref.prop)
            driver = ref.field() if ref.kind == query["measure"] else {query["select_ref"]: {query["expression_name"]: field}}
            scoped = [
                {
                    **item,
                    properties: {
                        **item.get(properties, {}),
                        **({props["back_color"]: pbir.gradient(heat["low"], heat["high"], heat["nulls"], driver)} if key == values else {}),
                    },
                    scope: {selector["data"]: [{wildcard: {matching: 1}}], selector["metadata"]: field},
                }
                for item in entries
            ]
            pbir.merge_entries(objects, key, scoped)


class Styling(Base):
    def _style(
        self,
        entry: dict,
        spec: dict,
        refs: dict[str, list[Ref]],
        gradient: bool | None = None,
        override: dict | None = None,
        colours: list[str] | None = None,
    ) -> dict:
        texts, given, vocab = self._texts(), self._keys(), pbir.names()
        options, kinds = config.data(*datafiles.REPORT_TEMPLATE)["options"], config.data(*datafiles.REPORT_SLOTS)["visual_kinds"]
        names, props, roles, query, selector = vocab["objects"], vocab["properties"], vocab["visual_roles"], vocab["query"], vocab["selector"]
        wildcard, matching = vocab["selector_data"]["data_view_wildcard"], vocab["data_view_wildcard"]["matching_option"]
        matrix, table = given["visual_matrix"], given["visual_table"]
        for option in options.values():
            if option in spec and not isinstance(spec[option], bool):
                raise SpecError(texts["option_bool"].format(visual=entry["visual"], title=spec.get(matrix, spec.get(table, "")), option=option))
        if entry["style"] == kinds["grid"]:
            objects = self._grid_objects()
            for key, entries in pbir.styled(override or {}).items():
                pbir.merge_entries(objects, key, entries)
            values, properties, scope = names["values"], names["properties"], names["selector"]
            query_ref = vocab["projection_values"]["query_ref"]
            if spec.get(options["heatmap"]):
                numeric = [ref for ref in refs.get(roles["values"], []) if ref.type in numeric_types()]
                if not numeric:
                    raise SpecError(texts["heatmap_numeric"].format(visual=entry["visual"], title=spec.get(matrix, spec.get(table, ""))))
                heat = self._style_of("heatmap")
                extra = pbir.styled(heat.get("objects") or {})
                _heatmap_typography(objects, extra, props, values, properties, scope)
                _heatmap_scoped(objects, extra, numeric, heat, values, properties, props, scope, query, query_ref, selector, wildcard, matching)
            self._style_databars(objects, entry, spec, refs, options, texts, roles, query, query_ref, scope, selector, matrix, table)
            return objects
        if entry["style"] != kinds["chart"]:
            return {}
        return self._style_chart(entry, spec, refs, given, gradient, colours, names, props, roles, query, selector, wildcard, matching)

    def _style_databars(self, objects, entry, spec, refs, options, texts, roles, query, query_ref, scope, selector, matrix, table) -> None:
        if spec.get(options["databars"]):
            numeric = [ref for ref in refs.get(roles["values"], []) if ref.type in numeric_types()]
            numeric = [ref for ref in numeric if ref.kind == query["measure"]] or numeric
            if not numeric:
                raise SpecError(texts["databars_numeric"].format(visual=entry["visual"], title=spec.get(matrix, spec.get(table, ""))))
            bars = pbir.styled(self._style_of("databars").get("objects") or {})
            for key, entries in bars.items():
                for ref in numeric:
                    objects[key] = [
                        *objects.get(key, []),
                        *({**e, scope: {selector["metadata"]: query_ref.format(entity=ref.entity, prop=ref.prop)}} for e in entries),
                    ]

    def _style_chart(self, entry, spec, refs, given, gradient, colours, names, props, roles, query, selector, wildcard, matching) -> dict:
        labels = spec.get(given["visual_labels"])
        if labels is None:
            labels = self._labels_by_default(entry, refs)
        objects = self._objects("chart")
        pbir.merge_entries(objects, names["labels"], [{names["properties"]: {props["show"]: pbir.literal(bool(labels))}}])
        if entry.get("axis"):
            pbir.merge_entries(objects, names["value_axis"], [{names["properties"]: {props["show"]: pbir.literal(not labels)}}])
            chart = self._style_of("chart")
            wanted = (self.rule("behaviour")["charts_value_gradient"] if gradient is None else gradient) and chart.get("low") and chart.get("high")
            y = roles["y"]
            if wanted and (labels or gradient is True) and len(refs.get(y, [])) == 1 and refs[y][0].kind == query["measure"]:
                low, high = (colours[0], colours[-1]) if colours else (chart["low"], chart["high"])
                fill = pbir.gradient(low, high, chart["nulls"], refs[y][0].field())
                objects[names["data_point"]] = [
                    {names["properties"]: {props["fill"]: fill}, names["selector"]: {selector["data"]: [{wildcard: {matching: 0}}]}}
                ]
        return objects

    def _labels_by_default(self, entry: dict, refs: dict[str, list[Ref]]) -> bool:
        rule, roles = self.rule("labels"), pbir.names()["visual_roles"]
        if entry.get("labels") is False:
            return False
        if entry.get("labels") is True:
            return True
        if roles["series"] in refs:
            return bool(rule["series"])
        if len(refs.get(roles["y"], [])) > 1:
            return bool(rule["several_measures"])
        if any(self.fields.is_time(r) for r in refs.get(roles["category"], [])):
            return bool(rule["time_category"])
        return bool(rule["default"])

    def _complete_databar_colors(self, objects: dict) -> None:
        vocab = pbir.names()
        names, bar = vocab["objects"], vocab["properties"]["data_bars"]
        formatting, properties = names["column_formatting"], names["properties"]
        bars = [entry[properties][bar] for entry in objects.get(formatting, []) if bar in entry[properties]]
        if not bars:
            return
        fills = {vocab["data_bars"][name]: pbir.solid(colour) for name, colour in vocab["data_bars_values"].items()}
        for entry in self._objects("databars").get(formatting, []):
            if not entry.get(names["selector"]):
                configured = entry[properties].get(bar, {})
                fills.update({key: configured[key] for key in fills if key in configured})
        for item in bars:
            for key, value in fills.items():
                item.setdefault(key, value)

    def _scoped_databars(self, objects: dict, refs: list[Ref], chosen: list[dict], kind: str, title: str) -> None:
        texts, vocab = self._texts(), pbir.names()
        names, keys = vocab["objects"], vocab["data_bars"]
        for column in chosen:
            index = column["index"]
            if index >= len(refs):
                raise SpecError(texts["databar_column"].format(kind=kind, title=title, index=index, count=len(refs)))
            ref = refs[index]
            if ref.type not in numeric_types():
                raise SpecError(texts["databar_type"].format(kind=kind, title=title, index=index, entity=ref.entity, prop=ref.prop, type=ref.type))
            properties = {
                vocab["properties"]["data_bars"]: {
                    keys["positive_color"]: {vocab["fill"]["solid"]: column["positive"]},
                    **({keys["negative_color"]: {vocab["fill"]["solid"]: column["negative"]}} if column["negative"] is not None else {}),
                    **({keys["axis_color"]: {vocab["fill"]["solid"]: column["axis"]}} if column["axis"] is not None else {}),
                    keys["hide_text"]: column["hide_text"],
                    keys["reverse_direction"]: column["reverse"],
                }
            }
            pbir.merge_entries(
                objects,
                names["column_formatting"],
                [
                    {
                        names["properties"]: pbir.styled(properties),
                        names["selector"]: {vocab["selector"]["metadata"]: vocab["projection_values"]["query_ref"].format(entity=ref.entity, prop=ref.prop)},
                    }
                ],
            )
