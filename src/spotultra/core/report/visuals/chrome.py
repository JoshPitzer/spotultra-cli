from ....errors import SpecError
from .. import pbir
from .base import Base


class Chrome(Base):
    def text_line(self, text: str, run: str) -> dict:
        vocab = pbir.names()
        names, props, paragraph, keys = vocab["objects"], vocab["properties"], vocab["paragraph"], vocab["visual_config"]
        style = self._style_of("text_runs")[run]
        aligned = {paragraph["horizontal_text_alignment"]: style["alignment"]} if style.get("alignment") else {}
        container = self._container("page_title")
        pbir.properties(container, names["padding"]).update({props[side]: pbir.literal(0) for side in ("top", "bottom", "left", "right")})
        return {
            keys["visual_type"]: vocab["visual_types"]["textbox"],
            keys["objects"]: {names["general"]: [{names["properties"]: {props["paragraphs"]: [{paragraph["text_runs"]: [pbir.run(text, style)], **aligned}]}}]},
            keys["container_objects"]: container,
        }

    def text_points(self, run: str) -> float:
        return pbir.points(str(self._style_of("text_runs")[run][pbir.names()["text_style"]["font_size"]]))

    def logo(self, name: str) -> dict:
        vocab = pbir.names()
        names, props, keys = vocab["objects"], vocab["properties"], vocab["visual_config"]
        section = self._style_of("logo")
        return {
            keys["visual_type"]: vocab["visual_types"]["image"],
            keys["objects"]: {
                names["general"]: [{names["properties"]: {props["image_url"]: pbir.resource(name)}}],
                names["image_scaling"]: [{names["properties"]: {props["image_scaling_type"]: pbir.literal(str(section["scaling"]))}}],
            },
            keys["container_objects"]: self._container("logo"),
        }

    def company(self, text: str) -> dict:
        vocab = pbir.names()
        names, props, paragraph, keys = vocab["objects"], vocab["properties"], vocab["paragraph"], vocab["visual_config"]
        runs = self._style_of("text_runs")
        return {
            keys["visual_type"]: vocab["visual_types"]["textbox"],
            keys["objects"]: {names["general"]: [{names["properties"]: {props["paragraphs"]: [{paragraph["text_runs"]: [pbir.run(text, runs["company"])]}]}}]},
            keys["container_objects"]: self._container("page_title"),
        }

    def banner(self, spec: dict) -> dict:
        given, vocab = self._keys(), pbir.names()
        keys, query_keys = vocab["visual_config"], vocab["visual_query"]
        objects = self._objects("banner")
        if spec.get(given["banner_color"]):
            colour = pbir.measure_color(self.fields.ref(spec[given["banner_color"]]).field())
            pbir.properties(objects, vocab["objects"]["value"])[vocab["properties"]["font_color"]] = colour
        return {
            keys["visual_type"]: vocab["visual_types"]["card"],
            keys["query"]: {
                query_keys["query_state"]: {
                    vocab["visual_roles"]["data"]: {query_keys["projections"]: [self.fields.ref(spec[given["banner_measure"]]).projection()]}
                }
            },
            keys["objects"]: objects,
            keys["container_objects"]: self._container("banner"),
        }

    def headline(self, measure: str) -> dict:
        vocab = pbir.names()
        keys, query_keys = vocab["visual_config"], vocab["visual_query"]
        ref = self.fields.ref(measure)
        if ref.kind != vocab["query"]["measure"]:
            raise SpecError(self._texts()["headline"].format(measure=measure))
        return {
            keys["visual_type"]: vocab["visual_types"]["card"],
            keys["query"]: {query_keys["query_state"]: {vocab["visual_roles"]["data"]: {query_keys["projections"]: [ref.projection()]}}},
            keys["objects"]: self._objects("headline"),
            keys["container_objects"]: self._container("headline"),
        }

    def text(self, text: str, body: str | None = None) -> dict:
        vocab = pbir.names()
        names, keys = vocab["objects"], vocab["visual_config"]
        title = text if body is not None else None
        return {
            keys["visual_type"]: vocab["visual_types"]["textbox"],
            keys["objects"]: {
                names["general"]: [
                    {names["properties"]: {vocab["properties"]["paragraphs"]: pbir.paragraphs(self._style_of("text_runs"), body if body is not None else text)}}
                ]
            },
            keys["container_objects"]: self._container("text", title),
        }

    def band(self, colour: str) -> dict:
        vocab = pbir.names()
        names, keys, selector = vocab["objects"], vocab["visual_config"], vocab["selector"]
        objects = self._objects("band")
        default = vocab["selector_values"]["default"]
        entry = next((e for e in objects.get(names["fill"], []) if e.get(names["selector"]) == {selector["id"]: default}), None)
        if entry is None:
            entry = {names["properties"]: {}, names["selector"]: {selector["id"]: default}}
            objects.setdefault(names["fill"], []).append(entry)
        entry.setdefault(names["properties"], {})[vocab["properties"]["fill_color"]] = pbir.solid(colour)
        return {
            keys["visual_type"]: vocab["visual_types"]["shape"],
            keys["query"]: {vocab["visual_query"]["query_state"]: {}},
            keys["objects"]: objects,
            keys["container_objects"]: self._container("band"),
        }

    def button(self, text: str, link: dict, tooltip: str, active: bool = False) -> dict:
        vocab = pbir.names()
        props = vocab["properties"]
        visual = self.face(text, active)
        visual[vocab["visual_config"]["container_objects"]][vocab["objects"]["visual_link"]] = [
            {vocab["objects"]["properties"]: {props["show"]: pbir.literal(True), props["tooltip"]: pbir.literal(tooltip)} | link}
        ]
        return visual

    def face(self, text: str, active: bool = False) -> dict:
        vocab = pbir.names()
        names, keys = vocab["objects"], vocab["visual_config"]
        objects = self._objects("button_active" if active else "button")
        for entry in objects.get(names["text"], []):
            if names["selector"] in entry:
                entry[names["properties"]][vocab["properties"]["text"]] = pbir.literal(text)
        return {
            keys["visual_type"]: vocab["visual_types"]["action_button"],
            keys["query"]: {vocab["visual_query"]["query_state"]: {}},
            keys["objects"]: objects,
            keys["container_objects"]: self._container("button_active" if active else "button"),
            keys["drill_filter_other_visuals"]: bool(self.rule("behaviour")["buttons_filter_other_visuals"]),
        }
