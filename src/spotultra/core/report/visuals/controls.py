from copy import deepcopy

from ....errors import SpecError
from .. import pbir
from ..theme import fill
from .base import Base


class Controls(Base):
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
