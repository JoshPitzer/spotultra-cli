from copy import deepcopy

from .... import config
from ....errors import SpecError
from .. import pbir
from ..theme import fill
from .base import Base

CONTROLS_PATH = ("report", "controls.yaml")


class Controls(Base):
    def control(self, item: dict, link: dict | None = None) -> dict:
        vocab = pbir.names()
        names, props, runs, keys, query = vocab["objects"], vocab["properties"], vocab["paragraph"], vocab["visual_config"], vocab["query"]
        style = fill({key: item[key] for key in ("objects", "container", "label_style")}, self.theme.values())
        container = pbir.styled(style["container"])
        if item["kind"] == config.data(*CONTROLS_PATH)["item_kinds"]["text"]:
            run = {key: value for key, value in style["label_style"].items() if key != "alignment"}
            paragraph = {
                runs["text_runs"]: [pbir.run(item["label"], run)],
                runs["horizontal_text_alignment"]: style["label_style"].get("alignment", vocab["alignment_values"]["left"]),
            }
            return {
                keys["visual_type"]: vocab["visual_types"]["textbox"],
                keys["objects"]: {names["general"]: [{names["properties"]: {props["paragraphs"]: [paragraph]}}]},
                keys["container_objects"]: container,
            }
        objects = pbir.styled(style["objects"])
        for source, written in zip(style["objects"].get(names["shape"], []), objects.get(names["shape"], []), strict=True):
            for key in vocab["shape"]["radii"]:
                if key in source.get(names["properties"], {}):
                    value = source[names["properties"]][key]
                    if type(value) is not int or value < 0:
                        raise SpecError(self._texts()["control_shape"].format(key=key))
                    written[names["properties"]][key] = {query["expr"]: {query["literal"]: {query["value"]: vocab["literals"]["integer"].format(value=value)}}}
        if item["label"] is not None:
            caption = pbir.run(item["label"], {key: value for key, value in style["label_style"].items() if key != "alignment"})[vocab["text_run"]["value"]]
            for entry in objects.get(names["text"], []):
                entry.setdefault(names["properties"], {})[props["text"]] = pbir.literal(caption)
        container[names["visual_link"]] = [{names["properties"]: {props["show"]: pbir.literal(link is not None), **(link or {})}}]
        return {
            keys["visual_type"]: vocab["visual_types"]["action_button"],
            keys["query"]: {vocab["visual_query"]["query_state"]: {}},
            keys["objects"]: objects,
            keys["container_objects"]: container,
            keys["drill_filter_other_visuals"]: False,
        }

    def page_button(self, text: str, link: dict | None = None, tooltip: str = "", active: bool = False) -> dict:
        vocab = pbir.names()
        names, props, keys, identity, states = vocab["objects"], vocab["properties"], vocab["visual_config"], vocab["selector"]["id"], vocab["selector_values"]
        shown = states["selected"] if active else states["default"]
        raw = {names["icon"]: (self._style_of("button").get("objects") or {}).get(names["icon"], [])}
        for key, entries in (self._style_of("navigation").get("objects") or {}).items():
            kept = []
            for entry in entries:
                state = (entry.get(names["selector"]) or {}).get(identity)
                if state is None or (state == states["hover"] and not active):
                    kept.append(entry)
                elif state == shown:
                    kept += [
                        {**entry, names["selector"]: {identity: name}} for name in ((states["default"], states["hover"]) if active else (states["default"],))
                    ]
            raw[key] = kept
        objects = pbir.styled(raw)
        for entry in objects.get(names["text"], []):
            if names["selector"] in entry:
                entry[names["properties"]][props["text"]] = pbir.literal(text)
        container = self._container("button")
        if link:
            container[names["visual_link"]] = [{names["properties"]: {props["show"]: pbir.literal(True), props["tooltip"]: pbir.literal(tooltip)} | link}]
        return {
            keys["visual_type"]: vocab["visual_types"]["action_button"],
            keys["query"]: {vocab["visual_query"]["query_state"]: {}},
            keys["objects"]: objects,
            keys["container_objects"]: container,
            keys["drill_filter_other_visuals"]: bool(self.rule("behaviour")["buttons_filter_other_visuals"]),
        }

    def _navigator(self) -> tuple[dict, str | None, int | None]:
        vocab = pbir.names()
        names, props = vocab["objects"], vocab["properties"]
        raw = deepcopy(self._style_of("navigation").get("objects") or {})
        grid = next((entry[names["properties"]] for entry in raw.get(names["layout"], []) if names["selector"] not in entry), {})
        along = next((key for key in (props["row_count"], props["column_count"]) if isinstance(grid.get(key), int) and grid[key] > 0), None)
        return raw, along, grid.pop(along) if along else None

    def navigation_room(self, box, pages: int):
        vocab = pbir.names()
        names, props = vocab["objects"], vocab["properties"]
        raw, along, cells = self._navigator()
        if cells is None or pages >= cells:
            return box
        gap = next((entry[names["properties"]].get(props["cell_padding"], 0) for entry in raw.get(names["layout"], []) if names["selector"] not in entry), 0)
        whole = box.height if along == props["row_count"] else box.width
        used = pages * ((whole + gap) // cells - gap) + (pages - 1) * gap
        return type(box)(box.x, box.y, box.width, used) if along == props["row_count"] else type(box)(box.x, box.y, used, box.height)

    def navigation(self, box) -> dict:
        vocab = pbir.names()
        keys = vocab["visual_config"]
        objects = pbir.styled(self._navigator()[0])
        return {
            keys["visual_type"]: vocab["visual_types"]["page_navigator"],
            keys["query"]: {vocab["visual_query"]["query_state"]: {}},
            keys["objects"]: objects,
            keys["container_objects"]: self._container("navigation"),
        }
