from .. import layout, pbir, regions
from ..fields import field_list
from .base import Base


class Chrome(Base):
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
