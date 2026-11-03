from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    name: str
    data_colors: list[str]
    colors: dict[str, str]
    fonts: dict[str, object]
    layout: dict[str, object]

    @classmethod
    def from_data(cls, base: dict, override: dict | None = None) -> "Theme":
        data = merged(base, override)
        return cls(data["name"], data["data_colors"], data["colors"], data["fonts"], data["layout"])

    def color(self, key: str) -> str:
        return self.colors[key]

    def font(self, key: str):
        return self.fonts[key]

    def size(self, key: str) -> int:
        return int(self.layout[key])

    def row_height(self, kind: str) -> int:
        return int(self.layout["row_heights"][kind])

    def tooltip_row_height(self, kind: str) -> int:
        return int(self.layout["tooltip_row_heights"][kind])

    def power_bi_theme(self) -> dict:
        c, f = self.color, self.font
        regular, semibold = f("family"), f("family_semibold")
        values = {"fontFamily": regular, "fontSize": f("grid"), "fontColor": _c(c("body")), "backColor": _c(c("panel")), "backColorSecondary": _c(c("band"))}
        grid = {"rowPadding": 4, "gridHorizontal": True, "gridHorizontalColor": _c(c("border")), "gridVertical": False}
        header = {"fontFamily": semibold, "fontSize": f("grid"), "fontColor": _c(c("header_text")), "backColor": _c(c("ink"))}
        total = {"fontFamily": semibold, "fontSize": f("grid"), "fontColor": _c(c("ink")), "backColor": _c(c("row_header"))}
        lines = {"lineStyles": [{"strokeWidth": 2, "showMarker": False}]}
        parts = {"labels": [{"labelStyle": "Data value, percent of total"}], "legend": [{"position": "RightCenter"}]}
        return {
            "name": self.name,
            "dataColors": self.data_colors,
            "background": c("panel"),
            "foreground": c("ink"),
            "tableAccent": self.data_colors[0],
            "textClasses": {
                "title": {"fontFace": semibold, "fontSize": f("visual_title"), "color": c("ink")},
                "header": {"fontFace": semibold, "fontSize": f("visual_title"), "color": c("ink")},
                "label": {"fontFace": regular, "fontSize": f("grid"), "color": c("body")},
                "callout": {"fontFace": semibold, "fontSize": f("card_value"), "color": c("ink")},
            },
            "visualStyles": {
                "*": {
                    "*": {
                        "title": [
                            {
                                "show": True,
                                "fontFamily": semibold,
                                "fontSize": f("visual_title"),
                                "fontColor": _c(c("ink")),
                                "bold": True,
                                "alignment": "left",
                                "titleWrap": True,
                            }
                        ],
                        "background": [{"show": True, "color": _c(c("panel")), "transparency": 0}],
                        "border": [{"show": True, "color": _c(c("border")), "radius": self.size("radius"), "width": 1}],
                        "dropShadow": [{"show": False}],
                        "dataPoint": [{"fillTransparency": 50, "borderShow": True, "borderColorMatchFill": True, "borderSize": 2}],
                        "categoryAxis": [
                            {"showAxisTitle": False, "gridlineShow": False, "fontFamily": regular, "fontSize": f("axis"), "labelColor": _c(c("muted"))}
                        ],
                        "valueAxis": [
                            {
                                "showAxisTitle": False,
                                "gridlineShow": True,
                                "gridlineColor": _c(c("gridline")),
                                "gridlineStyle": "dotted",
                                "gridlineThickness": 1,
                                "fontFamily": regular,
                                "fontSize": f("axis"),
                                "labelColor": _c(c("muted")),
                            }
                        ],
                        "labels": [{"fontFamily": regular, "fontSize": f("data_label"), "color": _c(c("body")), "labelPosition": "OutsideEnd", "bold": False}],
                        "legend": [{"showTitle": False, "fontFamily": regular, "fontSize": f("legend"), "labelColor": _c(c("muted")), "position": "Top"}],
                    }
                },
                "page": {"*": {"background": [{"color": _c(c("canvas")), "transparency": 0}], "outspace": [{"color": _c(c("canvas"))}]}},
                "textbox": {
                    "*": {
                        "title": [{"show": False}],
                        "background": [{"show": False}],
                        "border": [{"show": False}],
                        "padding": [{"top": 0, "bottom": 0, "left": 0, "right": 0}],
                        "visualHeader": [{"show": False}],
                    }
                },
                **{
                    kind: {"*": {"visualHeader": [{"show": False}], "background": [{"show": False}], "border": [{"show": False}]}}
                    for kind in ("actionButton", "bookmarkNavigator", "pageNavigator", "shape")
                },
                "cardVisual": {
                    "*": {
                        "value": [
                            {"$id": "default", "fontFamily": semibold, "fontSize": f("card_value"), "fontColor": _c(c("ink")), "horizontalAlignment": "center"}
                        ],
                        "label": [
                            {
                                "$id": "default",
                                "show": True,
                                "fontFamily": regular,
                                "fontSize": f("card_label"),
                                "fontColor": _c(c("muted")),
                                "horizontalAlignment": "center",
                                "matchValueAlignment": True,
                            }
                        ],
                        "outline": [{"$id": "default", "show": False}],
                        "referenceLabel": [{"$id": "default", "backgroundShow": False, "paddingUniform": 0}],
                        "referenceLabelTitle": [
                            {"$id": "default", "titleFontFamily": regular, "titleFontSize": f("card_reference"), "titleFontColor": _c(c("muted"))}
                        ],
                        "referenceLabelValue": [
                            {"$id": "default", "valueFontFamily": semibold, "valueFontSize": f("card_reference"), "valueFontColor": _c(c("ink"))}
                        ],
                        "referenceLabelDetail": [
                            {"$id": "default", "detailFontFamily": regular, "detailFontSize": f("card_reference"), "detailFontColor": _c(c("muted"))}
                        ],
                    }
                },
                "card": {
                    "*": {
                        "labels": [{"fontFamily": semibold, "fontSize": f("card_value"), "color": _c(c("ink"))}],
                        "categoryLabels": [{"show": True, "fontFamily": regular, "fontSize": f("card_label"), "color": _c(c("muted"))}],
                    }
                },
                "slicer": {
                    "*": {
                        "header": [{"show": True, "fontFamily": regular, "textSize": f("slicer_header"), "fontColor": _c(c("muted"))}],
                        "items": [{"fontFamily": regular, "textSize": f("slicer_item"), "fontColor": _c(c("body")), "padding": 4}],
                        "visualHeader": [{"show": False}],
                    }
                },
                "lineChart": {"*": lines},
                "areaChart": {"*": lines},
                "lineClusteredColumnComboChart": {"*": lines},
                "donutChart": {"*": parts},
                "pieChart": {"*": parts},
                "tableEx": {"*": {"columnHeaders": [header], "values": [values], "grid": [grid], "total": [total | {"totals": True}]}},
                "pivotTable": {
                    "*": {
                        "columnHeaders": [header],
                        "rowHeaders": [
                            {
                                "fontFamily": semibold,
                                "fontSize": f("grid"),
                                "fontColor": _c(c("ink")),
                                "backColor": _c(c("row_header")),
                                "stepped": True,
                                "steppedLayoutIndentation": 16,
                                "showExpandCollapseButtons": True,
                            }
                        ],
                        "values": [values],
                        "grid": [grid],
                        "total": [total],
                    }
                },
            },
        }


def merged(base: dict, override: dict | None) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in base.items()}
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key].update(value)
        else:
            out[key] = value
    return out


def _c(hex_color: str) -> dict:
    return {"solid": {"color": hex_color}}
