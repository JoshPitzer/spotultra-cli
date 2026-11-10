import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from ...errors import SpecError
from .. import specyaml
from ..model.semantic import Model
from . import layout, pbir, regions, slots
from .fields import Fields, Ref, field_list
from .regions import Layout
from .theme import Theme
from .visuals import VisualFactory

NULL_MODEL_ID = "00000000-0000-0000-0000-000000000000"
_REPORT_KEYS = {"name", "banner", "pages"}
_PAGE_KEYS = {"name", "subtitle", "headline", "filters", "slicers", "figures", "strip", "visuals", "views", "open", "tooltip", "drillthrough", "hidden"}
_FIGURE_KEYS = ("figures", "strip")
_TOOLTIP_KEYS = {"figures", "visuals"}
_VIEW_KEYS = {"name", "visuals"}
_GONE = {
    "rows": "list `slicers`, `figures`, `strip` and `visuals` on the page; the template arranges them",
    "cards": "the page key is `figures`",
    "height": "the template sizes rows",
    "theme": "the template owns the look; a project's `theme:` override lives in spotultra.yaml",
    "size": "the template's canvas sets the page size",
}
_CARRIED = ("subtitle", "headline", "filters", "slicers", "figures", "strip", "hidden")


def load(path: Path) -> dict:
    spec = specyaml.load(Path(path)) or {}
    if not isinstance(spec, dict) or not spec.get("pages"):
        raise SpecError(f"{path}: needs `pages`")
    errors = specyaml.Errors(path)
    for key in _unknown(spec, _REPORT_KEYS):
        errors.add(spec, key, f"unknown report key {key}; report keys are {', '.join(sorted(_REPORT_KEYS))}" + _gone(key))
    errors.check()
    return spec


def _gone(key: str) -> str:
    return f"; {_GONE[key]}" if key in _GONE else ""


def _unknown(container: dict, allowed: set[str]) -> list[str]:
    return [str(key) for key in container if key not in allowed]


@dataclass
class Context:
    ids: dict[str, str] = field(default_factory=dict)
    openers: dict[str, str] = field(default_factory=dict)
    bookmarks: list[dict] = field(default_factory=list)
    shown: set[str] = field(default_factory=set)
    outline: bool = False


class PageWriter:
    def __init__(
        self,
        page_id: str,
        spec: dict,
        factory: VisualFactory,
        banner: dict | None,
        errors: specyaml.Errors,
        report: dict,
        context: Context,
        frame: layout.Frame,
        tooltip_page: str | None = None,
    ):
        self.id, self.spec, self.factory, self.banner, self.errors, self.report, self.context, self.frame = (
            page_id,
            spec,
            factory,
            banner,
            errors,
            report,
            context,
            frame,
        )
        self.theme = factory.theme
        self.layout = Layout(self.theme.layout)
        self.containers: list[dict] = []
        self.hover: list[Ref] = []
        self.tooltip_page = tooltip_page
        self.body = layout.Box(frame.margin, frame.top, frame.content_width, frame.height - frame.margin - frame.top)
        self.bottom = frame.top

    def build(self) -> tuple[dict, list[dict], list]:
        name = self.spec["name"]
        for key in _unknown(self.spec, _PAGE_KEYS):
            self.errors.add(self.spec, key, f"page '{name}': unknown key {key}; page keys are {', '.join(sorted(_PAGE_KEYS))}" + _gone(key))
        figures = [(key, field_list(self.spec[key])) for key in self.spec if key in _FIGURE_KEYS and self.spec[key]]
        visuals = list(field_list(self.spec.get("visuals") or []))
        views = list(self.spec.get("views") or [])
        self.hover = self._card_refs(figures)
        if self.frame.chrome and self.layout.slots:
            return self._slotted(visuals)
        if self.frame.chrome:
            self.body = self._chrome(figures)
        y = self.body.y
        if not self.frame.chrome:
            y = self._stack(figures, y, self.body, int(self.layout.tooltip["row_heights"]["figures"]))
        leftover: list = []
        chunks = self._chunks(visuals, self.body.width)
        if chunks is None:
            return self._page(), self.containers, leftover
        shown = len(visuals)
        count = sum(len(items) for _, items in figures)
        if self.frame.chrome:
            buttons = int(self.layout.buttons["height"]) + self.frame.gap
            room = self.body.bottom - y - (buttons if views else 0)
            fit = self._capacity(room, count)
            groups = self._groups(chunks, self._rows_fit(room), fit)
            if len(groups) > 1:
                policy = str(self.layout.body["overflow"]) if not views else "builder"
                if policy == "views":
                    groups = self._groups(chunks, self._rows_fit(room - buttons), self._capacity(room - buttons, count))
                    wording = str(self.theme.style("wording")["overflow_view"])
                    views = [{"name": wording.format(n=i + 1), "visuals": [v for chunk in group for v in chunk]} for i, group in enumerate(groups)]
                    chunks, shown = [], 0
                elif policy == "pages":
                    chunks = groups[0]
                    shown = sum(len(chunk) for chunk in chunks)
                    leftover = [v for group in groups[1:] for chunk in group for v in chunk]
                else:
                    self._overflow(name, "", len(visuals), fit, bool(views))
                    return self._page(), self.containers, leftover
        y = self._rows(chunks, y, self.body, fill=not views)
        if views:
            y = self._views(views, y)
        self._budget(name, "", count, shown)
        return self._page(), self.containers, leftover

    def _slotted(self, visuals: list) -> tuple[dict, list[dict], list]:
        name, found = self.spec["name"], self.layout.slots
        for key in slots.UNPLACED:
            if self.spec.get(key):
                self.errors.add(self.spec, key, f"page '{name}': the template places a page by its slots and holds none for `{key}`")
        slicers, figures = (field_list(self.spec.get(key) or []) for key in ("slicers", "figures"))
        pages = [str(page["name"]) for page in self.report.get("pages") or [] if not page.get("hidden") and str(page["name"]) in self.context.ids]
        fillers = {
            "header": [self._title],
            "navigation": [lambda box, page=page: self._place(box, self._page_button(page)) for page in pages]
            if len(slots.of(found, "navigation")) > 1
            else [lambda box: self._place(box, self.factory.navigation())],
            "slicer": [lambda box, i=i, x=x: self._slicer(i, x, box) for i, x in enumerate(slicers)],
            "figure": [
                lambda box, i=i, x=x: self._attempt(*self._where("figures", i), lambda: self._place(box, self.factory.card(x, box.width)))
                for i, x in enumerate(figures)
            ],
            "visual": [
                lambda box, i=i, x=x: self._attempt(*self._where("visuals", i), lambda: self._data_visual(box, x, False)) for i, x in enumerate(visuals)
            ],
        }
        filled = []
        for role, items in fillers.items():
            held = slots.of(found, role)
            if role in slots.PAGE_KEYS and len(items) > len(held):
                key = slots.PAGE_KEYS[role]
                self.errors.add(
                    self.spec, key, f"page '{name}': {len(items)} {key} and the template holds {len(held)} {role} slots; move the rest to another page"
                )
            for slot, item in zip(held, items, strict=False):
                placed = len(self.containers)
                item(slot.box)
                filled.append(slot)
                held_back = slots.reserved(slot, slots.nested(slot, found)) if role in slots.PANELS else {}
                for container in self.containers[placed:]:
                    for side, depth in held_back.items():
                        pbir.properties(container["visual"]["visualContainerObjects"], "padding")[side] = pbir.literal(depth)
        if self.context.outline:
            for slot in found:
                if slot not in filled:
                    self._place(slot.box, self.factory.page_button(slot.role) if slot.role == "navigation" else self.factory.face(slot.role))
        return self._page(), self.containers, []

    def _page_button(self, page: str) -> dict:
        link = {"type": pbir.literal("PageNavigation"), "navigationSection": pbir.literal(self.context.ids[page])}
        return self.factory.page_button(page, link, page, page == self.spec["name"])

    def _where(self, key: str, index: int) -> tuple:
        located = self.spec[key] if isinstance(self.spec.get(key), list) else None
        return (located, index) if located is not None else (self.spec, key)

    def _chrome(self, figures: list[tuple[str, list]]) -> layout.Box:
        gap = self.frame.gap
        slicers = field_list(self.spec.get("slicers") or [])
        holder = self.layout.holder("slicers")
        inline = slicers if slicers and holder and len(slicers) <= int(holder[1]["capacity"]) else []
        region_slicers = [] if inline else slicers
        if region_slicers and not self.layout.region("slicers"):
            self.errors.add(
                self.spec,
                "slicers",
                f"page '{self.spec['name']}': {len(slicers)} slicers, and the template's layout places none in the header or the footer and has no "
                "slicers region: fewer slicers on this page, or a template that gives them a region",
            )
            region_slicers = []
        if figures and not self.layout.region("figures"):
            self.errors.add(self.spec, figures[0][0], f"page '{self.spec['name']}': the template's layout has no figures region for its figures and strip")
            figures = []
        headline = str(self.spec["headline"]) if self.spec.get("headline") else ""
        if headline and not self.layout.region("headline"):
            self.errors.add(self.spec, "headline", f"page '{self.spec['name']}': the template's layout has no headline region")
            headline = ""
        heights: dict[str, int] = {}
        for name, region in self.layout.bands():
            if name in regions.CHROME:
                if any(self._content(item, inline) for item in [*region["left"], *region["right"]]):
                    heights[name] = regions.band_height(region, 1, gap)
            elif name == "headline" and headline:
                heights[name] = regions.band_height(region, 1, gap)
            elif name == "slicers" and region_slicers:
                lines = self._slicer_lines(region, len(region_slicers))
                if lines:
                    heights[name] = regions.band_height(region, lines, gap)
            elif name == "figures" and figures:
                width = self.frame.content_width - 2 * int(region["padding"])
                stack = [self._figure_height(region, key, items, width) for key, items in figures]
                heights[name] = sum(stack) + gap * (len(stack) - 1) + 2 * int(region["padding"])
        boxes, body = regions.carve(self.frame, [(name, str(region["side"]), heights[name]) for name, region in self.layout.bands() if name in heights])
        for name, box in boxes.items():
            region = self.layout.region(name)
            if region["background"] != regions.NONE:
                self._place(box, self.factory.band(self.theme.resolve(str(region["background"]))))
        for name, box in boxes.items():
            region = self.layout.region(name)
            inside = regions.inner(box, int(region["padding"]))
            if name in regions.CHROME:
                self._chrome_items(region, inside, inline)
            elif name == "headline":
                self._attempt(self.spec, "headline", lambda b=inside: self._place(b, self.factory.headline(headline)))
            elif name == "slicers":
                self._slicers(region, inside, region_slicers)
            else:
                self._stack(figures, inside.y, inside, int(region["height"]))
        return body

    def _content(self, item: str, inline: list) -> bool:
        brand = self.theme.brand
        return {
            "title": True,
            "logo": brand["logo"] != regions.NONE,
            "company": bool(brand["company"]),
            "navigation": True,
            "slicers": bool(inline),
            "banner": bool(self.banner),
            "open": bool(field_list(self.spec.get("open") or [])),
            "back": self.spec["name"] in self.context.openers,
        }[item]

    def _item_width(self, item: str, box: layout.Box, inline: list) -> int | None:
        gap, buttons = self.frame.gap, self.layout.buttons
        if item == "navigation":
            return min(max(len(self.context.shown), 1) * int(buttons["width"]), box.width // 2)
        if item == "logo":
            return int(self.theme.brand["logo_width"])
        if item == "company":
            fit = self.theme.fit
            return int(len(str(self.theme.brand["company"])) * pbir.points(str(self.theme.font("company"))) * fit["pt_px"] * fit["label_char"] + fit["inner"])
        if item == "slicers":
            return len(inline) * int(self.layout.region("slicers")["width"]) + gap * (len(inline) - 1)
        if item == "open":
            count = len(field_list(self.spec.get("open") or []))
            return count * int(buttons["width"]) + gap * (count - 1)
        if item == "back":
            return int(buttons["width"])
        return None

    def _chrome_items(self, region: dict, box: layout.Box, inline: list) -> None:
        gap = self.frame.gap
        left = [item for item in region["left"] if self._content(item, inline)]
        right = [item for item in region["right"] if self._content(item, inline)]
        items = [(item, self._item_width(item, box, inline)) for item in [*left, *right]]
        fixed = sum(w for _, w in items if w is not None)
        free = max(box.width - fixed - gap * (len(items) - 1), 0)
        flexible = any(w is None for _, w in items)
        x = box.x
        for n, (item, w) in enumerate(items):
            if n == len(left) and not flexible:
                x = box.right - sum(w for _, w in items[n:]) - gap * (len(items) - n - 1)
            width = free if w is None else w
            self._item(item, layout.Box(x, box.y, width, box.height), inline)
            x += width + gap

    def _item(self, item: str, box: layout.Box, inline: list) -> None:
        buttons, wording = self.layout.buttons, self.theme.style("wording")
        height = int(buttons["height"])
        if item == "title":
            self._title(box)
        elif item == "logo":
            self._place(box, self.factory.logo(str(self.theme.brand["logo"])))
        elif item == "company":
            self._place(box, self.factory.company(str(self.theme.brand["company"])))
        elif item == "navigation":
            self._place(layout.Box(box.x, layout.centred(box, height), box.width, height), self.factory.navigation())
        elif item == "slicers":
            region = self.layout.region("slicers")
            slicer_height = int(region["height"])
            boxes = layout.left_aligned(self.frame, box.x, layout.centred(box, slicer_height), slicer_height, [int(region["width"])] * len(inline))
            for index, (text, slot) in enumerate(zip(inline, boxes, strict=True)):
                self._slicer(index, text, slot)
        elif item == "banner":
            self._attempt(self.report, "banner", lambda: self._place(box, self.factory.banner(self.banner)))
        elif item == "open":
            targets = field_list(self.spec.get("open") or [])
            boxes = layout.left_aligned(self.frame, box.x, layout.centred(box, height), height, [int(buttons["width"])] * len(targets))
            for name, slot in zip(targets, boxes, strict=True):
                target = self.context.ids.get(str(name))
                if not target:
                    self.errors.add(self.spec, "open", f"page '{self.spec['name']}': open names page '{name}', which is not in this report")
                    continue
                link = {"type": pbir.literal("PageNavigation"), "navigationSection": pbir.literal(target)}
                self._place(slot, self.factory.button(str(wording["open_button_label"]).format(name=name), link, str(wording["open_button"]).format(name=name)))
        else:
            opener = self.context.openers[self.spec["name"]]
            link = {"type": pbir.literal("PageNavigation"), "navigationSection": pbir.literal(self.context.ids[opener])}
            slot = layout.Box(box.x, layout.centred(box, height), box.width, height)
            self._place(
                slot, self.factory.button(str(wording["back_button"]).format(name=opener), link, str(wording["back_button_tooltip"]).format(name=opener))
            )

    def _title(self, box: layout.Box) -> None:
        subtitle, limit = str(self.spec.get("subtitle") or ""), int(self.layout.budgets["subtitle_chars"])
        if len(subtitle) > limit:
            self.errors.add(
                self.spec,
                "subtitle",
                f"page '{self.spec['name']}': subtitle is {len(subtitle)} characters, the header fits {limit}: one line naming the scope; "
                "the date basis belongs in measure descriptions and visual titles",
            )
        self._place(box, self.factory.title_block(self.spec["name"], self.spec.get("subtitle")))

    def _slicer(self, index: int, text, box: layout.Box) -> None:
        located = self.spec["slicers"] if isinstance(self.spec.get("slicers"), list) else None
        where = (located, index) if located is not None else (self.spec, "slicers")
        self._attempt(*where, lambda b=box, x=text: self._place(b, *self.factory.slicer(x, f"{self.id}_s{self._next_name()}")))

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

    def _figure_height(self, region: dict, key: str, items: list, width: int) -> int:
        height = int(region["height"])
        if key == "figures" and self._with_context(items):
            height += int(region["context_height"])
        lines = self._card_lines(region, width, len(items)) if key == "figures" and not self._as_strip(items) else 1
        return height * lines + self.frame.gap * (lines - 1)

    def _stack(self, figures: list[tuple[str, list]], y: int, area: layout.Box, height: int) -> int:
        region = self.layout.region("figures")
        if figures and not region:
            self.errors.add(self.spec, figures[0][0], f"page '{self.spec['name']}': the template's layout has no figures region for its figures and strip")
            return y
        for key, items in figures:
            y = self._figure_row(region, key, items, y, area, height) + self.frame.gap
        return y

    def _figure_row(self, region: dict, key: str, items: list, y: int, area: layout.Box, height: int) -> int:
        located = self.spec[key] if isinstance(self.spec.get(key), list) else None
        if key == "strip" or self._as_strip(items):
            box = layout.Box(area.x, y, area.width, height)
            self._attempt(self.spec, key, lambda b=box: self._place(b, self.factory.strip(items, b.width)))
            self.bottom = max(self.bottom, box.bottom)
            return box.bottom
        if self._with_context(items):
            height += int(region["context_height"])
        lines = self._card_lines(region, area.width, len(items))
        per_line = -(-len(items) // lines)
        for i, item in enumerate(items):
            line, column = divmod(i, per_line)
            chunk = items[line * per_line : (line + 1) * per_line]
            box = layout.split_row(self.frame, y + line * (height + self.frame.gap), height, [1.0] * len(chunk), x0=area.x, width=area.width)[column]
            where = (located, i) if located is not None else (self.spec, key)
            self._attempt(*where, lambda b=box, x=item: self._place(b, self.factory.card(x, b.width)))
        bottom = y + height * lines + self.frame.gap * (lines - 1)
        self.bottom = max(self.bottom, bottom)
        return bottom

    def _as_strip(self, items: list) -> bool:
        region = self.layout.region("figures")
        limits = self.factory.rule("limits")
        return (
            bool(region) and region["style"] == "strip" and not self._with_context(items) and int(limits["strip_min"]) <= len(items) <= int(limits["strip_max"])
        )

    def _card_lines(self, region: dict, width: int, count: int) -> int:
        return layout.lines_for(count, regions.per_line(width, int(region["min_width"]), self.frame.gap))

    @staticmethod
    def _with_context(items: list) -> bool:
        return any(isinstance(v, dict) and (v.get("with") or v.get("trend")) for v in items)

    def _card_refs(self, figures: list[tuple[str, list]]) -> list[Ref]:
        refs: list[Ref] = []
        for _, items in figures:
            for item in items:
                text = next(k for k in item if k not in ("with", "trend")) if isinstance(item, dict) else item
                try:
                    refs.append(self.factory.fields.ref(text))
                except SpecError:
                    continue
        return refs

    def _chunks(self, visuals: list, width: int) -> list[list] | None:
        grid = self.frame.chrome and self.frame.columns > 0
        per_row = self.frame.columns if grid else self.layout.per_row(self.frame.chrome)
        chunks: list[list] = []
        used = per_row
        for i, visual in enumerate(visuals):
            span = self._span(visual, grid, i)
            if span is None:
                return None
            if used + span > per_row:
                chunks.append([])
                used = 0
            chunks[-1].append(visual)
            used += span
        return chunks

    def _span(self, visual, grid: bool, index: int) -> int | None:
        width = visual.get("width", 1) if isinstance(visual, dict) else 1
        located = self.spec["visuals"] if isinstance(self.spec.get("visuals"), list) else self.spec
        key = index if located is not self.spec else "visuals"
        if isinstance(width, bool) or not isinstance(width, (int, float)) or width <= 0:
            self.errors.add(located, key, f"page '{self.spec['name']}': `width` must be a number above zero, not {width!r}")
            return None
        if grid and (not isinstance(width, int) or width > self.frame.columns):
            self.errors.add(located, key, f"page '{self.spec['name']}': `width` is a whole number of columns from 1 to {self.frame.columns}, not {width!r}")
            return None
        return int(width) if grid else 1

    def _rows_fit(self, room: int) -> int:
        return self.layout.rows_fit(room, self.frame.gap, self.frame.chrome)

    def _capacity(self, room: int, figures: int) -> int:
        budgets = self.layout.budgets
        rows = self._rows_fit(room)
        return max(min(rows * (self.frame.columns or self.layout.per_row(True)), int(budgets["visuals"]), int(budgets["page"]) - figures), 0)

    def _groups(self, chunks: list[list], rows_fit: int, capacity: int) -> list[list[list]]:
        rows_fit = max(rows_fit, 1)
        groups: list[list[list]] = [[]]
        count = 0
        for chunk in chunks:
            if groups[-1] and (len(groups[-1]) >= rows_fit or count + len(chunk) > capacity):
                groups.append([])
                count = 0
            groups[-1].append(chunk)
            count += len(chunk)
        return groups if chunks else []

    def _overflow(self, name: str, label: str, count: int, fit: int, views: bool) -> None:
        remedy = "fewer charts and tables in this view, or another view" if views else "group the rest into `views`, or move them to a page reached by `open`"
        self.errors.add(
            self.spec,
            "visuals",
            f"page '{name}'{label}: {count} charts and tables, and the template fits {fit} on this page; {remedy}",
        )

    def _rows(self, chunks: list[list], y: int, area: layout.Box, fill: bool, hidden: bool = False) -> int:
        if not chunks:
            return y
        gap = self.frame.gap
        chrome = self.frame.chrome
        row_h = int(self.layout.body["row_height"]) if chrome else int(self.layout.tooltip["row_heights"]["visuals"])
        room = area.bottom - y
        if chrome and row_h * len(chunks) + gap * (len(chunks) - 1) > room:
            row_h = max(int(self.layout.body["min_row_height"]), layout.snap(self.frame, (room - gap * (len(chunks) - 1)) // len(chunks)))
        heights = [row_h] * len(chunks)
        left = room - (row_h * len(chunks) + gap * (len(chunks) - 1))
        if fill and heights[-1] + left >= int(row_h * float(self.layout.body["row_fill_min"])):
            heights[-1] += left
        grid = chrome and self.frame.columns > 0
        located = self.spec["visuals"] if isinstance(self.spec.get("visuals"), list) else None
        index = 0
        for chunk, height in zip(chunks, heights, strict=True):
            weights = [float(v.get("width", 1)) if isinstance(v, dict) else 1.0 for v in chunk]
            boxes = layout.split_row(self.frame, y, height, weights, x0=area.x, width=area.width, grid=grid)
            for visual, box in zip(chunk, boxes, strict=True):
                where = (located, index) if located is not None else (self.spec, "visuals")
                self._attempt(*where, lambda b=box, x=visual: self._data_visual(b, x, hidden))
                index += 1
            y += height + gap
            self.bottom = max(self.bottom, y - gap)
        return y - gap

    def _data_visual(self, box: layout.Box, spec: dict, hidden: bool) -> None:
        visual, filters, _ = self.factory.data_visual(spec, self._next_name(), self.hover, self.tooltip_page)
        self._place(box, visual, filters, hidden)

    def _views(self, views: list, y: int) -> int:
        labels = []
        for i, view in enumerate(views):
            if not isinstance(view, dict) or not view.get("name") or not view.get("visuals"):
                self.errors.add(views, i, f"page '{self.spec['name']}': each view needs `name` and `visuals`")
                return y
            for key in _unknown(view, _VIEW_KEYS):
                self.errors.add(
                    view, key, f"page '{self.spec['name']}', view '{view['name']}': unknown key {key}; a view holds `name` and `visuals`" + _gone(key)
                )
            labels.append(str(view["name"]))
        most = int(self.factory.rule("limits")["views"])
        if len(views) > most:
            self.errors.add(self.spec, "views", f"page '{self.spec['name']}': {len(views)} views; keep to {most} or split the page")
        height = int(self.layout.buttons["height"])
        wording = self.theme.style("wording")
        buttons: list[tuple[str, str]] = []
        boxes = layout.split_row(self.frame, y, height, [1.0] * len(labels), x0=self.body.x, width=self.body.width)
        for i, (label, box) in enumerate(zip(labels, boxes, strict=True)):
            link = {"type": pbir.literal("Bookmark"), "bookmark": pbir.literal(f"{self.id}_view{i + 1}")}
            off = self._place(box, self.factory.button(label, link, str(wording["view_button"]).format(label=label)), hidden=i == 0)
            on = self._place(box, self.factory.button(label, link, str(wording["view_button_active"]).format(label=label), active=True), hidden=i != 0)
            buttons.append((off, on))
        top = y + height + self.frame.gap
        members: list[list[str]] = []
        bottom = top
        figures = sum(len(field_list(self.spec[key])) for key in _FIGURE_KEYS if self.spec.get(key))
        for i, (view, label) in enumerate(zip(views, labels, strict=True)):
            visuals = list(field_list(view["visuals"]))
            before = len(self.containers)
            chunks = self._chunks(visuals, self.body.width)
            if chunks is None:
                return y
            fit = self._capacity(self.body.bottom - top, figures)
            if len(self._groups(chunks, self._rows_fit(self.body.bottom - top), fit)) > 1:
                self._overflow(self.spec["name"], f", view '{label}'", len(visuals), fit, True)
            else:
                bottom = max(bottom, self._rows(chunks, top, self.body, fill=True, hidden=i > 0))
            self._budget(self.spec["name"], f", view '{label}'", figures, len(visuals))
            members.append([c["name"] for c in self.containers[before:]])
        for i, label in enumerate(labels):
            shown = [*members[i], buttons[i][1], *(buttons[j][0] for j in range(len(labels)) if j != i)]
            hidden = [*(n for j, names in enumerate(members) if j != i for n in names), buttons[i][0], *(buttons[j][1] for j in range(len(labels)) if j != i)]
            self.context.bookmarks.append(pbir.bookmark(f"{self.id}_view{i + 1}", label, self.id, shown, hidden))
        return bottom

    def _budget(self, name: str, label: str, figures: int, visuals: int) -> None:
        total, charts = int(self.layout.budgets["page"]), int(self.layout.budgets["visuals"])
        if figures + visuals > total or visuals > charts:
            count = f"{figures + visuals} figures and visuals" if figures + visuals > total else f"{visuals} charts and tables"
            limit = total if figures + visuals > total else charts
            self.errors.add(
                self.spec,
                "visuals" if visuals else "figures",
                f"page '{name}'{label}: {count} on one canvas, the template's limit is {limit}; "
                "fewer figures, or group the charts into `views`, or move detail to a page reached by `open`",
            )

    def _attempt(self, container, key, action) -> None:
        try:
            action()
        except SpecError as e:
            if container is None:
                self.errors.messages.append(str(e))
            else:
                self.errors.add(container, key, str(e))

    def _next_name(self) -> str:
        return f"{self.id}_v{len(self.containers) + 1:02d}"

    def _place(self, box: layout.Box, visual: dict, filters: list[dict] | None = None, hidden: bool = False) -> str:
        n = len(self.containers) + 1
        container = {
            "$schema": f"{pbir.SCHEMA}/visualContainer/2.4.0/schema.json",
            "name": self._next_name(),
            "position": {"x": box.x, "y": box.y, "z": n * 100, "width": box.width, "height": box.height, "tabOrder": n * 100},
            "visual": visual,
        }
        if hidden:
            container["isHidden"] = True
        if filters:
            container["filterConfig"] = {"filters": filters}
        if box.x < self.frame.margin or box.right > self.frame.right:
            self.errors.messages.append(f"page '{self.spec['name']}': visual {container['name']} runs outside the margins ({box.x} to {box.right} px)")
        self.containers.append(container)
        return container["name"]

    def _page(self) -> dict:
        page = {
            "$schema": f"{pbir.SCHEMA}/page/{'2.1.0' if not self.frame.chrome else '1.0.0'}/schema.json",
            "name": self.id,
            "displayName": self.spec["name"],
            "displayOption": "FitToPage" if self.frame.chrome else "ActualSize",
            "height": self.frame.height if self.frame.chrome else min(self.frame.height, self.bottom + self.frame.margin),
            "width": self.frame.width,
            "objects": pbir.styled(self.theme.style("page").get("objects") or {}),
        }
        background = self.layout.canvas["background"]
        if self.frame.chrome and background["image"] != regions.NONE:
            image = {
                "name": pbir.literal(str(background["image"])),
                "url": pbir.resource(str(background["image"])),
                "scaling": pbir.literal(str(background["scaling"])),
            }
            pbir.properties(page["objects"], "background").update({"image": {"image": image}, "transparency": pbir.literal(int(background["transparency"]))})
        if not self.frame.chrome:
            page["type"] = "Tooltip"
        fields = self.factory.fields
        filters = []
        for i, f in enumerate(field_list(self.spec.get("filters") or [])):
            self._attempt(self.spec, "filters", lambda x=f, n=i: filters.append(fields.filter(x, f"{self.id}_pf{n}")))
        if self.spec.get("drillthrough"):

            def bind() -> None:
                column = fields.ref(self.spec["drillthrough"]).field()
                filters.insert(0, {"name": f"{self.id}_dt", "field": column, "type": "Categorical", "howCreated": "Drillthrough"})
                page["pageBinding"] = pbir.drillthrough_binding(self.id, f"{self.id}_dt", column)

            self._attempt(self.spec, "drillthrough", bind)
        if filters:
            page["filterConfig"] = {"filters": filters}
        if self.spec.get("hidden") or not self.frame.chrome:
            page["visibility"] = "HiddenInViewMode"
        return page


def write(
    spec: dict,
    model: Model,
    out_dir: Path,
    library: dict,
    data_source: str,
    model_id: str | None = None,
    spec_path: Path | None = None,
    override: dict | None = None,
    outline: bool = False,
) -> dict:
    theme = Theme.from_data(library["theme"], library["layout"], override, library["power-bi-theme"], library["styles"])
    frames = Layout(theme.layout)
    factory = VisualFactory(theme, Fields(model), library["visuals"], library.get("rules"))
    banner = {"measure": spec["banner"]} if isinstance(spec.get("banner"), str) else spec.get("banner")
    root = Path(out_dir) / f"{spec.get('name', model.name)}.Report"
    if root.exists():
        shutil.rmtree(root)
    _write_static(root, theme, model, data_source, model_id or NULL_MODEL_ID, factory.rule("behaviour")["report"], library.get("assets") or {})
    pages_dir = root / "definition" / "pages"
    errors = specyaml.Errors(spec_path)
    pages = [(i, p) for i, p in enumerate(spec["pages"]) if isinstance(p, dict) and p.get("name")]
    for i, p in enumerate(spec["pages"]):
        if not isinstance(p, dict) or not p.get("name"):
            errors.add(spec["pages"], i, "each page needs `name`")
    context = Context({p["name"]: _page_id(i, p["name"]) for i, p in pages}, outline=outline)
    context.shown = {context.ids[p["name"]] for _, p in pages if not p.get("hidden")}
    for _, p in pages:
        for target in field_list(p.get("open") or []):
            context.openers.setdefault(str(target), p["name"])
    wording = theme.style("wording")
    order, count = [], 0
    for i, page_spec in pages:
        page_id = _page_id(i, page_spec["name"])
        tip_id = f"{page_id}_tip" if page_spec.get("tooltip") else None
        page, containers, leftover = PageWriter(page_id, page_spec, factory, banner, errors, spec, context, frames.frame(), tip_id).build()
        count += _emit(pages_dir, page_id, page, containers, order)
        if tip_id:
            tip_spec = _tooltip_spec(page_spec, str(wording["tooltip_page"]), errors)
            tip, tip_containers, _ = PageWriter(tip_id, tip_spec, factory, None, errors, spec, context, frames.tooltip_frame()).build()
            count += _emit(pages_dir, tip_id, tip, tip_containers, order)
        n = 2
        while leftover:
            more = {
                **{k: page_spec[k] for k in _CARRIED if k in page_spec},
                "name": str(wording["overflow_page"]).format(name=page_spec["name"], n=n),
                "visuals": leftover,
            }
            page, containers, leftover = PageWriter(f"{page_id}_{n}", more, factory, banner, errors, spec, context, frames.frame(), tip_id).build()
            count += _emit(pages_dir, f"{page_id}_{n}", page, containers, order)
            n += 1
    errors.check()
    _json(pages_dir / "pages.json", {"$schema": f"{pbir.SCHEMA}/pagesMetadata/1.0.0/schema.json", "pageOrder": order, "activePageName": order[0]})
    for bookmark in context.bookmarks:
        _json(root / "definition" / "bookmarks" / f"{bookmark['name']}.bookmark.json", bookmark)
    if context.bookmarks:
        items = [{"name": b["name"]} for b in context.bookmarks]
        _json(root / "definition" / "bookmarks" / "bookmarks.json", {"$schema": f"{pbir.SCHEMA}/bookmarksMetadata/1.0.0/schema.json", "items": items})
    return {"folder": root, "pages": len(order), "visuals": count, "bookmarks": len(context.bookmarks), "warnings": list(factory.notes)}


def _tooltip_spec(page_spec: dict, wording: str, errors: specyaml.Errors) -> dict:
    tooltip = page_spec["tooltip"]
    if not isinstance(tooltip, dict):
        errors.add(page_spec, "tooltip", f"page '{page_spec['name']}': `tooltip` holds `figures` and `visuals`, the hover page's content")
        return {"name": wording.format(name=page_spec["name"])}
    for key in _unknown(tooltip, _TOOLTIP_KEYS):
        errors.add(tooltip, key, f"page '{page_spec['name']}': `tooltip` holds `figures` and `visuals`, not {key}" + _gone(key))
    return {"name": wording.format(name=page_spec["name"]), **{k: v for k, v in tooltip.items() if k in _TOOLTIP_KEYS}}


def _page_id(index: int, name: str) -> str:
    return f"p{index + 1:02d}_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:30]


def _emit(pages_dir: Path, page_id: str, page: dict, containers: list[dict], order: list[str]) -> int:
    _json(pages_dir / page_id / "page.json", page)
    for c in containers:
        _json(pages_dir / page_id / "visuals" / c["name"] / "visual.json", c)
    order.append(page_id)
    return len(containers)


def _write_static(root: Path, theme: Theme, model: Model, data_source: str, model_id: str, report: dict, assets: dict) -> None:
    theme_file = f"{theme.name}.json"
    resources = root / "StaticResources" / "RegisteredResources"
    _json(resources / theme_file, theme.power_bi_theme() | {"name": theme_file})
    used = [name for name in (theme.brand["logo"], Layout(theme.layout).canvas["background"]["image"]) if name != regions.NONE]
    items = [{"name": theme_file, "path": theme_file, "type": "CustomTheme"}]
    for name in dict.fromkeys(used):
        (resources / name).write_bytes(assets[name])
        items.append({"name": name, "path": name, "type": "Image"})
    connection = f"Data Source={data_source};Initial Catalog={model.name};semanticmodelid={model_id}"
    reference = {"connectionString": connection}
    _json(
        root / "definition.pbir",
        {"$schema": f"{pbir.SCHEMA}Properties/2.0.0/schema.json", "version": "4.0", "datasetReference": {"byConnection": reference}},
    )
    _json(root / "definition" / "version.json", {"$schema": f"{pbir.SCHEMA}/versionMetadata/1.0.0/schema.json", "version": "2.0.0"})
    _json(
        root / "definition" / "report.json",
        {
            "$schema": f"{pbir.SCHEMA}/report/1.0.0/schema.json",
            "layoutOptimization": "None",
            "themeCollection": {"customTheme": {"name": theme_file, "reportVersionAtImport": "5.59", "type": "RegisteredResources"}},
            "resourcePackages": [{"name": "RegisteredResources", "type": "RegisteredResources", "items": items}],
            "settings": {
                "useStylableVisualContainerHeader": bool(report["use_stylable_visual_container_header"]),
                "defaultDrillFilterOtherVisuals": bool(report["default_drill_filter_other_visuals"]),
                "allowChangeFilterTypes": bool(report["allow_change_filter_types"]),
            },
        },
    )


def _json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False))
