from .. import headers, layout, regions, text_metrics
from ..theme import fill
from .base import Base


class Slicers(Base):
    def _slicer(self, index: int, text, box: layout.Box, override: dict | None = None, others: list[layout.Box] | None = None) -> None:
        located = self.spec["slicers"] if isinstance(self.spec.get("slicers"), list) else None
        where = (located, index) if located is not None else (self.spec, "slicers")
        self._attempt(*where, lambda b=box, x=text: self._labelled_slicer(b, x, override, others or []))

    def _slicer_room(self, box: layout.Box, visual: dict, others: list[layout.Box], caption: str) -> layout.Box:
        needed = self.factory.slicer_height(visual)
        if needed is None or needed <= box.height:
            return box
        beside = [other for other in others if other.x < box.right and box.x < other.right]
        floor = min([self.frame.height, *(other.y for other in beside if other.y >= box.bottom)])
        ceiling = max([0, *(other.bottom for other in beside if other.bottom <= box.y)])
        down = min(needed - box.height, floor - box.bottom)
        up = min(needed - box.height - down, box.y - ceiling)
        grown = layout.Box(box.x, box.y - up, box.width, box.height + down + up)
        if grown.height < needed:
            note = (
                f"page '{self.spec['name']}' slicer '{caption}': its header and dropdown at the recorded font sizes need about {needed}px of height "
                f"and the slot has {grown.height}px with its clear space, so the input may be cut off. Review a taller slicer element or smaller sizes."
            )
            if note not in self.factory.notes:
                self.factory.notes.append(note)
        return grown

    def _labelled_slicer(self, box: layout.Box, text, override: dict | None, others: list[layout.Box]) -> None:
        visual, filters = self.factory.slicer(text, f"{self.id}_s{self._next_name()}", override)
        label = (override or {}).get("label")
        if not label or visual["visualType"] != "slicer":
            self._place(self._slicer_room(box, visual, others, self.factory.slicer_caption(text)), visual, filters)
            return
        left, top, right, bottom = label["input"]
        self._place(layout.Box(left, top, right - left, bottom - top), visual, filters)
        left, top, right, bottom = label["box"]
        style = fill(label["style"], self.theme.values())
        top, bottom = text_metrics.line_room(top, bottom, style["fontSize"], 1, self.frame.height)
        self._place(layout.Box(left, top, right - left, bottom - top), headers.child({"kind": "text", "style": style}, self.factory.slicer_caption(text)))

    def _slicer_lines(self, region: dict, count: int) -> int:
        width = self.frame.content_width - 2 * int(region["padding"])
        capacity = regions.per_line(width, int(region["width"]), self.frame.gap)
        if count > capacity and region["overflow"] == "refuse":
            self.errors.add(
                self.spec,
                "slicers",
                f"page '{self.spec['name']}': {count} slicers and the template's slicers region holds {capacity} on one line and does not wrap",
            )
            return 0
        return layout.lines_for(count, capacity)

    def _slicers(self, region: dict, box: layout.Box, slicers: list) -> None:
        width, height, gap = int(region["width"]), int(region["height"]), self.frame.gap
        capacity = regions.per_line(box.width, width, gap)
        y = box.y
        for start in range(0, len(slicers), capacity):
            chunk = slicers[start : start + capacity]
            boxes = (
                layout.split_row(self.frame, y, height, [1.0] * len(chunk), x0=box.x, width=box.width)
                if region["fill"]
                else layout.left_aligned(self.frame, box.x, y, height, [width] * len(chunk))
            )
            for offset, (text, slot) in enumerate(zip(chunk, boxes, strict=True)):
                self._slicer(start + offset, text, slot)
            y += height + gap
