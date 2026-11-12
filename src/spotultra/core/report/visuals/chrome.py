from ....errors import SpecError
from .. import pbir
from .base import Base


class Chrome(Base):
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

    def text(self, text: str, body: str | None = None) -> dict:
        title = text if body is not None else None
        return {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": pbir.paragraphs(self._style_of("text_runs"), body if body is not None else text)}}]},
            "visualContainerObjects": self._container("text", title),
        }

    def band(self, colour: str) -> dict:
        objects = self._objects("band")
        entry = next((e for e in objects.get("fill", []) if e.get("selector") == {"id": "default"}), None)
        if entry is None:
            entry = {"properties": {}, "selector": {"id": "default"}}
            objects.setdefault("fill", []).append(entry)
        entry.setdefault("properties", {})["fillColor"] = pbir.solid(colour)
        return {"visualType": "shape", "query": {"queryState": {}}, "objects": objects, "visualContainerObjects": self._container("band")}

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
