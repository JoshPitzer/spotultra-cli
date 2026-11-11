import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ...errors import SpecError
from .. import specyaml, storage
from ..model.semantic import Model
from . import controls, figure_render, headers, layout, navigation, pbir, regions, slots, text_metrics
from .fields import Fields, Ref, field_list
from .regions import Layout
from .theme import Theme, fill
from .visuals import VisualFactory

NULL_MODEL_ID = "00000000-0000-0000-0000-000000000000"
_REPORT_KEYS = {"name", "banner", "pages"}
_PAGE_KEYS = {
    "name",
    "subtitle",
    "headline",
    "filters",
    "slicers",
    "figures",
    "strip",
    "visuals",
    "views",
    "open",
    "tooltip",
    "drillthrough",
    "hidden",
    "controls",
    "headers",
}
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
_CARRIED = ("subtitle", "headline", "filters", "slicers", "figures", "strip", "hidden", "controls", "headers")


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
    control_bookmarks: list[tuple[str, str]] = field(default_factory=list)
    slot_visuals: dict[str, dict[str, list[str]]] = field(default_factory=dict)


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
        if self.spec.get("controls") and not (self.frame.chrome and self.layout.slots):
            self.errors.add(self.spec, "controls", f"page '{name}': control bindings require a template with interpreted control slots")
        if self.spec.get("headers") and not (self.frame.chrome and self.layout.slots):
            self.errors.add(self.spec, "headers", f"page '{name}': header bindings require a template with interpreted header slots")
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

    def _slot_visuals(self, role: str, ordinal: int, start: int) -> None:
        if self.context.outline:
            self.context.slot_visuals.setdefault(self.id, {})[f"{role}:{ordinal}"] = [item["name"] for item in self.containers[start:]]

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

    def _headers(self, found: list[slots.Slot]) -> list[slots.Slot]:
        held = slots.of(found, "header")
        bindings = self.spec.get("headers", {})
        if not isinstance(bindings, dict):
            self.errors.add(self.spec, "headers", "headers must map interpreted dynamic text ids to measure names")
            return held
        known = {item["id"] for slot in held for item in slot.header.get("items", []) if item.get("kind") == "text" and "intent" in item.get("content", {})}
        for identity, binding in bindings.items():
            if identity not in known:
                self.errors.add(self.spec, "headers", f"header binding {identity!r} does not name dynamic text in the template")
            for problem in headers.binding_problems(binding):
                self.errors.add(bindings, identity, f"header {identity!r}: {problem}")
        for ordinal, slot in enumerate(held, 1):
            placed = len(self.containers)
            problems = headers.definition_problems(slot.header)
            if problems:
                for problem in problems:
                    self.errors.add(self.spec, "headers", problem)
                continue
            try:
                appearance = {
                    "surface": fill(slot.header["surface"], self.theme.values()),
                    "items": [{**item, "style": fill(item["style"], self.theme.values())} if item["kind"] == "text" else item for item in slot.header["items"]],
                }
            except SpecError as error:
                self.errors.add(self.spec, "headers", str(error))
                continue
            problems = headers.definition_problems(appearance)
            if problems:
                for problem in problems:
                    self.errors.add(self.spec, "headers", problem)
                continue
            self._place(slot.box, headers.surface(appearance["surface"]))
            for item in appearance["items"]:
                self._attempt(self.spec, "headers", lambda item=item: self._header_item(item, bindings))
            self._slot_visuals(slot.role, ordinal, placed)
        return held

    def _header_item(self, item: dict, bindings: dict) -> None:
        text, ref = None, None
        if item["kind"] == "text":
            content = item["content"]
            if "text" in content:
                text = content["text"]
            else:
                binding = bindings.get(item["id"], content["binding"])
                problems = headers.binding_problems(binding)
                if problems:
                    raise SpecError(f"header {item['id']!r}: {'; '.join(problems)}")
                if binding is None:
                    if not self.context.outline:
                        raise SpecError(f"header {item['id']!r} requires a report measure binding for {content['intent']!r}")
                    text = content["preview"]
                    note = f"header {item['id']!r} uses explicit sample content until its report measure is bound"
                    if note not in self.factory.notes:
                        self.factory.notes.append(note)
                else:
                    ref = self.factory.fields.ref(binding)
                    if ref.kind != "Measure":
                        raise SpecError(f"header {item['id']!r} must bind a measure, not a column")
        left, top, right, bottom = item["box"]
        if item["kind"] == "text":
            lines = 1 if text is None else text.count("\n") + 1
            top, bottom = text_metrics.line_room(top, bottom, item["style"]["fontSize"], lines, self.frame.height)
        self._place(layout.Box(left, top, right - left, bottom - top), headers.child(item, text, ref))

    def _controls(self, found: list[slots.Slot]) -> list[slots.Slot]:
        held = slots.of(found, "control")
        bindings = self.spec.get("controls", {})
        if not isinstance(bindings, dict):
            self.errors.add(self.spec, "controls", "controls must map interpreted control ids to action bindings")
            return held
        known = {item["id"] for slot in held for item in slot.control.get("items", []) if item.get("kind") == "button"}
        for identity, binding in bindings.items():
            if identity not in known:
                self.errors.add(self.spec, "controls", f"control binding {identity!r} does not name a button in the template")
            for problem in controls.binding_problems(binding):
                self.errors.add(bindings, identity, f"control {identity!r}: {problem}")
        for ordinal, slot in enumerate(held, 1):
            placed = len(self.containers)
            if not slot.control:
                self.errors.add(
                    self.spec, "controls", "a control slot requires its interpreted staged definition; refine the controls stage and regenerate the template"
                )
                continue
            for item in slot.control["items"]:
                binding = bindings.get(item["id"], item["binding"])
                if item["kind"] == "text":
                    link = None
                elif controls.binding_problems(binding):
                    continue
                else:
                    link = self._control_link(item["id"], binding)
                left, top, right, bottom = item["box"]
                self._place(layout.Box(left, top, right - left, bottom - top), self.factory.control(item, link))
            self._slot_visuals(slot.role, ordinal, placed)
        return held

    def _control_link(self, identity: str, binding: dict | None) -> dict | None:
        if binding is None:
            if self.context.outline:
                self.factory.notes.append(f"control {identity!r} is shown as a visual reference until its report action is bound")
            else:
                self.errors.add(self.spec, "controls", f"control {identity!r} requires a report action binding")
            return None
        kind = binding["type"]
        native = {"clear_slicers": "ClearAllSlicers", "apply_slicers": "ApplyAllSlicers", "back": "Back"}
        if kind in native:
            return {"type": pbir.literal(native[kind])}
        target = binding["target"]
        if kind == "page":
            if target not in self.context.ids:
                if self.context.outline:
                    self.factory.notes.append(f"control {identity!r} references page {target!r}, which is absent from the preview")
                else:
                    self.errors.add(self.spec, "controls", f"control {identity!r} targets unknown page {target!r}")
                return None
            return {"type": pbir.literal("PageNavigation"), "navigationSection": pbir.literal(self.context.ids[target])}
        if kind == "url":
            return {"type": pbir.literal("WebUrl"), "webUrl": pbir.literal(target)}
        if self.context.outline and target not in {bookmark["name"] for bookmark in self.context.bookmarks}:
            self.factory.notes.append(f"control {identity!r} references bookmark {target!r}, which is absent from the preview")
            return None
        self.context.control_bookmarks.append((identity, target))
        return {"type": pbir.literal("Bookmark"), "bookmark": pbir.literal(target)}

    def _navigation_item(self, slot: slots.Slot, page: str) -> None:
        if not slot.navigation:
            self._place(slot.box, self._page_button(page))
            return
        active = page == self.spec["name"]
        asset = slot.navigation.get("selected_asset")
        if active and asset:
            self._place(slot.box, headers.stretched_image(asset))
        link = {"type": pbir.literal("PageNavigation"), "navigationSection": pbir.literal(self.context.ids[page]), "tooltip": pbir.literal(page)}
        item, note = navigation.button(slot.navigation, slot.box, page, active, self.theme.fit)
        if note and note not in self.factory.notes:
            self.factory.notes.append(note)
        self._place(slot.box, self.factory.control(item, link))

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
            placed = layout.Box(box.x, layout.centred(box, height), box.width, height)
            self._place(placed, self.factory.navigation(placed))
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
        subtitle = self._subtitle()
        sizes = [self.factory.text_points(run) for run in ("page_title", "page_subtitle")]
        height = round(box.height * sizes[0] / sum(sizes)) if subtitle else box.height
        self._place(layout.Box(box.x, box.y, box.width, height), self.factory.text_line(self.spec["name"], "page_title"))
        if subtitle:
            self._place(layout.Box(box.x, box.y + height, box.width, box.height - height), self.factory.text_line(subtitle, "page_subtitle"))

    def _subtitle(self) -> str:
        subtitle, limit = str(self.spec.get("subtitle") or ""), int(self.layout.budgets["subtitle_chars"])
        if len(subtitle) > limit:
            self.errors.add(
                self.spec,
                "subtitle",
                f"page '{self.spec['name']}': subtitle is {len(subtitle)} characters, the header fits {limit}: one line naming the scope; "
                "the date basis belongs in measure descriptions and visual titles",
            )
        return subtitle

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
                text = next(k for k in item if k not in ("with", "trend", "components")) if isinstance(item, dict) else item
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

    def _data_visual(self, box: layout.Box, spec: dict, hidden: bool, override: dict | None = None) -> None:
        visual, filters, _ = self.factory.data_visual(spec, self._next_name(), self.hover, self.tooltip_page, override)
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
    palette_members: dict | None = None,
) -> dict:
    theme = Theme.from_data(library["theme"], library["layout"], override, library["power-bi-theme"], library["styles"])
    frames = Layout(theme.layout)
    factory = VisualFactory(
        theme,
        Fields(model),
        library["visuals"],
        library.get("rules"),
        palette_members=palette_members,
        catalog_defaults=library.get("catalog_defaults"),
        catalog_components=library.get("catalog_components"),
        visual_authoring=library.get("visual_authoring"),
    )
    banner = {"measure": spec["banner"]} if isinstance(spec.get("banner"), str) else spec.get("banner")
    destination = storage.child_path(out_dir, spec.get("name", model.name), ".Report")
    with storage.staged_directory(destination) as root:
        _write_static(
            root,
            theme,
            model,
            data_source,
            model_id or NULL_MODEL_ID,
            factory.rule("behaviour")["report"],
            library.get("assets") or {},
            library.get("asset_types") or {},
        )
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
        for item in library.get("catalog_bookmarks") or []:
            target = order[item["page"] % len(order)]
            bookmark = pbir.bookmark(item["name"], item["displayName"], target, [], [])
            bookmark["options"]["suppressActiveSection"] = False
            context.bookmarks.append(bookmark)
        known_bookmarks = {bookmark["name"] for bookmark in context.bookmarks}
        for identity, target in context.control_bookmarks:
            if target not in known_bookmarks:
                errors.messages.append(f"control {identity!r} targets unknown bookmark {target!r}")
        errors.check()
        _json(pages_dir / "pages.json", {"$schema": f"{pbir.SCHEMA}/pagesMetadata/1.0.0/schema.json", "pageOrder": order, "activePageName": order[0]})
        for bookmark in context.bookmarks:
            _json(storage.child_path(root / "definition" / "bookmarks", bookmark["name"], ".bookmark.json"), bookmark)
        if context.bookmarks:
            items = [{"name": b["name"]} for b in context.bookmarks]
            _json(root / "definition" / "bookmarks" / "bookmarks.json", {"$schema": f"{pbir.SCHEMA}/bookmarksMetadata/1.0.0/schema.json", "items": items})
    return {
        "folder": destination,
        "pages": len(order),
        "visuals": count,
        "bookmarks": len(context.bookmarks),
        "warnings": list(dict.fromkeys(factory.notes)),
        "slot_visuals": context.slot_visuals,
    }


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


def _write_static(root: Path, theme: Theme, model: Model, data_source: str, model_id: str, report: dict, assets: dict, asset_types: dict | None = None) -> None:
    resources = root / "StaticResources" / "RegisteredResources"
    theme_path = storage.child_path(resources, theme.name, ".json")
    theme_file = theme_path.name
    _json(theme_path, theme.power_bi_theme() | {"name": theme_file})
    used = [name for name in (theme.brand["logo"], Layout(theme.layout).canvas["background"]["image"]) if name != regions.NONE]
    used.extend(slot.navigation["selected_asset"] for slot in Layout(theme.layout).slots if slot.navigation.get("selected_asset"))
    used.extend(item["asset"] for slot in Layout(theme.layout).slots for item in slot.header.get("items", []) if item.get("kind") == "image")
    asset_types = asset_types or {}
    used.extend(asset_types)
    items = [{"name": theme_file, "path": theme_file, "type": "CustomTheme"}]
    for name in dict.fromkeys(used):
        if name not in assets:
            raise SpecError(f"the template references missing image asset {name!r}")
        storage.child_path(resources, name).write_bytes(assets[name])
        resource_type = asset_types.get(name, "Image")
        if resource_type not in ("Image", "ShapeMap"):
            raise SpecError(f"catalog resource {name!r} has unsupported type {resource_type!r}")
        items.append({"name": name, "path": name, "type": resource_type})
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
