from .. import figure_render, layout, pbir, slots, text_metrics
from ..fields import field_list
from ..theme import fill
from .base import Base


class Slotted(Base):
    def _slotted(self, visuals: list) -> tuple[dict, list[dict], list]:
        name, found = self.spec["name"], self.layout.slots
        for key in slots.UNPLACED:
            if self.spec.get(key):
                self.errors.add(self.spec, key, f"page '{name}': the template places a page by its slots and holds none for `{key}`")
        slicers, figures = (field_list(self.spec.get(key) or []) for key in ("slicers", "figures"))
        slicer_slots = slots.of(found, "slicer")
        figure_slots = slots.of(found, "figure")
        visual_slots = slots.of(found, "visual")
        nav_slots = slots.of(found, "navigation")
        pages = [str(page["name"]) for page in self.report.get("pages") or [] if not page.get("hidden") and str(page["name"]) in self.context.ids]
        fillers = {
            "title": [lambda box: self._slotted_text(box, name, "title")],
            "subtitle": [lambda box: self._slotted_text(box, self._subtitle(), "subtitle")] if self.spec.get("subtitle") else [],
            "navigation": [lambda box, slot=slot, page=page: self._navigation_item(slot, page) for slot, page in zip(nav_slots, pages, strict=False)]
            if len(nav_slots) > 1 or any(slot.navigation for slot in nav_slots)
            else [lambda box: self._place(self.factory.navigation_room(box, len(pages)), self.factory.navigation(box))],
            "slicer": [
                lambda box, i=i, x=x: self._slicer(i, x, box, slicer_slots[i].slicer, [slot.box for slot in found if slot is not slicer_slots[i]])
                for i, x in enumerate(slicers)
            ],
            "figure": [
                lambda box, i=i, x=x: self._attempt(*self._where("figures", i), lambda: self._slotted_figure(box, x, figure_slots[i].figure))
                for i, x in enumerate(figures)
            ],
            "visual": [
                lambda box, i=i, x=x: self._attempt(*self._where("visuals", i), lambda: self._data_visual(box, x, False, visual_slots[i].visual))
                for i, x in enumerate(visuals)
            ],
        }
        filled = []
        panels = []
        for role, items in fillers.items():
            held = slots.of(found, role)
            if role in slots.PAGE_KEYS and len(items) > len(held):
                key = slots.PAGE_KEYS[role]
                self.errors.add(
                    self.spec, key, f"page '{name}': {len(items)} {key} and the template holds {len(held)} {role} slots; move the rest to another page"
                )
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
                        pbir.properties(container["visual"]["visualContainerObjects"], "padding")[side] = pbir.literal(depth)
        filled.extend(self._controls(found))
        filled.extend(self._headers(found))
        if self.context.outline:
            for slot in found:
                if slot not in filled:
                    if slot.role in ("control", "header"):
                        continue
                    if slot.role in slots.PANELS:
                        panels.append(len(self.containers))
                    placed = len(self.containers)
                    self._place(slot.box, self.factory.page_button(slot.role) if slot.role == "navigation" else self.factory.face(slot.role))
                    self._slot_visuals(slot.role, slots.of(found, slot.role).index(slot) + 1, placed)
        positions = [container["position"] for container in self.containers]
        boxes = [layout.Box(p["x"], p["y"], p["width"], p["height"]) for p in positions]
        levels = [p["z"] for p in positions]
        for position, rank in zip(positions, slots.paint_order(boxes, panels), strict=True):
            position["z"] = levels[rank]
        return self._page(), self.containers, []

    def _slotted_text(self, box: layout.Box, text: str, role: str) -> None:
        visual = self.factory.text_line(text, f"page_{role}")
        self._place(box, visual)
        run = visual["objects"]["general"][0]["properties"]["paragraphs"][0]["textRuns"][0]
        style = run["textStyle"]
        size = style.get("fontSize")
        if size is None:
            return
        lines = text_metrics.wrapped_lines(run["value"], style, box.width, self.theme.fit)
        needed = lines * text_metrics.line_height(size)
        if needed > box.height:
            self.factory.notes.append(
                f"page '{self.spec['name']}' {role}: the replacement text at {size} is estimated to need {lines} {'line' if lines == 1 else 'lines'}, "
                f"{needed}px high in a {box.width}px-wide slot with {box.height}px of height. "
                f"Shorten the replacement text or review a larger {role} room with `spotultra example <id> layers --layer header --regions <boxes>`."
            )

    def _slotted_figure(self, box: layout.Box, item, style: dict) -> None:
        if style.get("components"):
            for region, native in figure_render.visuals(box, fill(style, self.theme.values()), item, self.factory.fields, self.factory.notes):
                self._place(region, native)
        else:
            self._place(box, self.factory.card(item, box.width, style))
