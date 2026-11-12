from ....errors import SpecError
from .. import pbir
from ..fields import Ref
from .base import Base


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
