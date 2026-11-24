import math

from .. import figure_render, layout, pbir, slots, text_metrics
from ..fields import field_list
from ..theme import fill
from .base import Base


class Slotted(Base):
    def _slotted(self, visuals: list) -> tuple[dict, list[dict], list]:
        given, texts, roles, vocab = self._keys(), self._texts(), self._slots()["roles"], pbir.names()
        name, found = self.spec[given["page_name"]], self.layout.slots
        for key in slots.UNPLACED:
            if self.spec.get(key):
                self.errors.add(self.spec, key, texts["unplaced"].format(name=name, key=key))
        slicers, figures = (field_list(self.spec.get(key) or []) for key in (given["slicers"], given["figures"]))
        slicer_slots = slots.of(found, roles["slicer"])
        figure_slots = slots.of(found, roles["figure"])
        visual_slots = slots.of(found, roles["visual"])
        nav_slots = slots.of(found, roles["navigation"])
        fillers = self._slotted_fillers(visuals, name, given, roles, found, slicers, figures, slicer_slots, figure_slots, visual_slots, nav_slots)
        filled, panels = self._slotted_fill(fillers, found, name, texts, vocab)
        filled.extend(self._controls(found))
        filled.extend(self._headers(found))
        if self.context.outline:
            for slot in found:
                if slot not in filled:
                    if slot.role in (roles["control"], roles["header"]):
                        continue
                    if slot.role in slots.PANELS:
                        panels.append(len(self.containers))
                    placed = len(self.containers)
                    self._place(slot.box, self.factory.page_button(slot.role) if slot.role == roles["navigation"] else self.factory.face(slot.role))
                    self._slot_visuals(slot.role, slots.of(found, slot.role).index(slot) + 1, placed)
        at = vocab["position"]
        positions = [container[vocab["visual"]["position"]] for container in self.containers]
        boxes = [layout.Box(p[at["x"]], p[at["y"]], p[at["width"]], p[at["height"]]) for p in positions]
        levels = [p[at["z"]] for p in positions]
        for position, rank in zip(positions, slots.paint_order(boxes, panels), strict=True):
            position[at["z"]] = levels[rank]
        return self._page(), self.containers, []

    def _slotted_fillers(self, visuals, name, given, roles, found, slicers, figures, slicer_slots, figure_slots, visual_slots, nav_slots) -> dict:
        page_name, hidden = given["page_name"], given["hidden"]
        pages = [str(page[page_name]) for page in self.report.get(given["pages"]) or [] if not page.get(hidden) and str(page[page_name]) in self.context.ids]
        fillers = {
            roles["title"]: [lambda box: self._slotted_text(box, name, roles["title"])],
            roles["subtitle"]: [lambda box: self._slotted_text(box, self._subtitle(), roles["subtitle"])] if self.spec.get(given["subtitle"]) else [],
            roles["navigation"]: [lambda box, slot=slot, page=page: self._navigation_item(slot, page) for slot, page in zip(nav_slots, pages, strict=False)]
            if len(nav_slots) > 1 or any(slot.navigation for slot in nav_slots)
            else [lambda box: self._place(self.factory.navigation_room(box, len(pages)), self.factory.navigation(box))],
            roles["slicer"]: [
                lambda box, i=i, x=x: self._slicer(i, x, box, slicer_slots[i].slicer, [slot.box for slot in found if slot is not slicer_slots[i]])
                for i, x in enumerate(slicers)
            ],
            roles["figure"]: [
                lambda box, i=i, x=x: self._attempt(*self._where(given["figures"], i), lambda: self._slotted_figure(box, x, figure_slots[i].figure))
                for i, x in enumerate(figures)
            ],
            roles["visual"]: [
                lambda box, i=i, x=x: self._attempt(*self._where(given["visuals"], i), lambda: self._data_visual(box, x, False, visual_slots[i].visual))
                for i, x in enumerate(visuals)
            ],
        }
        return fillers

    def _slotted_fill(self, fillers, found, name, texts, vocab) -> tuple[list, list]:
        filled = []
        panels = []
        held_in, padding = vocab["visual"]["visual"], vocab["objects"]["padding"]
        container_objects = vocab["visual_config"]["container_objects"]
        for role, items in fillers.items():
            held = slots.of(found, role)
            if role in slots.PAGE_KEYS and len(items) > len(held):
                key = slots.PAGE_KEYS[role]
                self.errors.add(self.spec, key, texts["slots_held"].format(name=name, count=len(items), key=key, held=len(held), role=role))
            spreads = role in slots.PAGE_KEYS and not self.context.outline
            rooms = slots.spread(held, len(items), found, role in slots.PANELS) if spreads else [slot.box for slot in held]
            for ordinal, (slot, item, room) in enumerate(zip(held, items, rooms, strict=False), 1):
                placed = len(self.containers)
                item(room)
                self._slot_visuals(slot.role, ordinal, placed)
                filled.append(slot)
                if role in slots.PANELS:
                    panels.extend(range(placed, len(self.containers)))
                held_back = slots.reserved(slot, slots.nested(slot, found)) if role in slots.PANELS else {}
                for container in self.containers[placed:]:
                    for side, depth in held_back.items():
                        pbir.properties(container[held_in][container_objects], padding)[side] = pbir.literal(depth)
        return filled, panels

    def _slotted_text(self, box: layout.Box, text: str, role: str) -> None:
        vocab = pbir.names()
        objects, paragraph, run_keys = vocab["objects"], vocab["paragraph"], vocab["text_run"]
        visual = self.factory.text_line(text, f"page_{role}")
        self._place(box, visual)
        general = visual[vocab["visual_config"]["objects"]][objects["general"]][0][objects["properties"]]
        run = general[vocab["properties"]["paragraphs"]][0][paragraph["text_runs"]][0]
        style = run[run_keys["text_style"]]
        size = style.get(vocab["text_style"]["font_size"])
        if size is None:
            return
        lines = text_metrics.wrapped_lines(run[run_keys["value"]], style, box.width, self.theme.fit)
        needed = lines * text_metrics.line_height(size)
        if needed > box.height:
            texts = self._texts()
            note = texts["text_room_one"] if lines == 1 else texts["text_room"]
            wide = math.ceil(text_metrics.text_width(run[run_keys["value"]], style, self.theme.fit))
            page = self.spec[self._keys()["page_name"]]
            self.factory.notes.append(
                note.format(name=page, role=role, size=size, lines=lines, needed=needed, width=box.width, height=box.height, text_width=wide)
            )

    def _slotted_figure(self, box: layout.Box, item, style: dict) -> None:
        if style.get("components"):
            for region, native in figure_render.visuals(box, fill(style, self.theme.values()), item, self.factory.fields, self.factory.notes):
                self._place(region, native)
        else:
            self._place(box, self.factory.card(item, box.width, style))
