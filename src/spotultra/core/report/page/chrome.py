from .... import config, datafiles
from .. import layout, pbir, regions
from ..fields import field_list
from .base import Base


class Chrome(Base):
    @staticmethod
    def _chrome_words() -> dict:
        return config.data(*datafiles.REPORT_REGIONS)["chrome_items"]

    def _chrome(self, figures: list[tuple[str, list]]) -> layout.Box:
        given, texts = self._keys(), self._texts()
        names, band = regions.REGION, regions.BAND
        gap = self.frame.gap
        slicers = field_list(self.spec.get(given["slicers"]) or [])
        holder = self.layout.holder(self._chrome_words()["slicers"])
        inline = slicers if slicers and holder and len(slicers) <= int(holder[1]["capacity"]) else []
        region_slicers = [] if inline else slicers
        if region_slicers and not self.layout.region("slicers"):
            self.errors.add(
                self.spec,
                given["slicers"],
                texts["slicers_region"].format(name=self.spec[given["page_name"]], count=len(slicers)),
            )
            region_slicers = []
        if figures and not self.layout.region("figures"):
            self.errors.add(self.spec, figures[0][0], texts["figures_region"].format(name=self.spec[given["page_name"]]))
            figures = []
        headline = str(self.spec[given["headline"]]) if self.spec.get(given["headline"]) else ""
        if headline and not self.layout.region("headline"):
            self.errors.add(self.spec, given["headline"], texts["headline_region"].format(name=self.spec[given["page_name"]]))
            headline = ""
        heights: dict[str, int] = {}
        for name, region in self.layout.bands():
            if name in regions.CHROME:
                if any(self._content(item, inline) for item in [*region["left"], *region["right"]]):
                    heights[name] = regions.band_height(region, 1, gap)
            elif name == names["headline"] and headline:
                heights[name] = regions.band_height(region, 1, gap)
            elif name == names["slicers"] and region_slicers:
                lines = self._slicer_lines(region, len(region_slicers))
                if lines:
                    heights[name] = regions.band_height(region, lines, gap)
            elif name == names["figures"] and figures:
                width = self.frame.content_width - 2 * int(region[band["padding"]])
                stack = [self._figure_height(region, key, items, width) for key, items in figures]
                heights[name] = sum(stack) + gap * (len(stack) - 1) + 2 * int(region[band["padding"]])
        boxes, body = regions.carve(self.frame, [(name, str(region[band["side"]]), heights[name]) for name, region in self.layout.bands() if name in heights])
        for name, box in boxes.items():
            region = self.layout.region(name)
            if region[band["background"]] != regions.NONE:
                self._place(box, self.factory.band(self.theme.resolve(str(region[band["background"]]))))
        for name, box in boxes.items():
            region = self.layout.region(name)
            inside = regions.inner(box, int(region[band["padding"]]))
            if name in regions.CHROME:
                self._chrome_items(region, inside, inline)
            elif name == names["headline"]:
                self._attempt(self.spec, given["headline"], lambda b=inside: self._place(b, self.factory.headline(headline)))
            elif name == names["slicers"]:
                self._slicers(region, inside, region_slicers)
            else:
                self._stack(figures, inside.y, inside, int(region["height"]))
        return body

    def _content(self, item: str, inline: list) -> bool:
        brand, words, given = self.theme.brand, self._chrome_words(), self._keys()
        return {
            words["title"]: True,
            words["logo"]: brand["logo"] != regions.NONE,
            words["company"]: bool(brand["company"]),
            words["navigation"]: True,
            words["slicers"]: bool(inline),
            words["banner"]: bool(self.banner),
            words["open"]: bool(field_list(self.spec.get(given["open"]) or [])),
            words["back"]: self.spec[given["page_name"]] in self.context.openers,
        }[item]

    def _item_width(self, item: str, box: layout.Box, inline: list) -> int | None:
        gap, buttons, words = self.frame.gap, self.layout.buttons, self._chrome_words()
        if item == words["navigation"]:
            return min(max(len(self.context.shown), 1) * int(buttons["width"]), box.width // 2)
        if item == words["logo"]:
            return int(self.theme.brand["logo_width"])
        if item == words["company"]:
            fit = self.theme.fit
            return int(len(str(self.theme.brand["company"])) * pbir.points(str(self.theme.font("company"))) * fit["pt_px"] * fit["label_char"] + fit["inner"])
        if item == words["slicers"]:
            return len(inline) * int(self.layout.region("slicers")["width"]) + gap * (len(inline) - 1)
        if item == words["open"]:
            count = len(field_list(self.spec.get(self._keys()["open"]) or []))
            return count * int(buttons["width"]) + gap * (count - 1)
        if item == words["back"]:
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
        words, given = self._chrome_words(), self._keys()
        height = int(buttons["height"])
        if item == words["title"]:
            self._title(box)
        elif item == words["logo"]:
            self._place(box, self.factory.logo(str(self.theme.brand["logo"])))
        elif item == words["company"]:
            self._place(box, self.factory.company(str(self.theme.brand["company"])))
        elif item == words["navigation"]:
            placed = layout.Box(box.x, layout.centred(box, height), box.width, height)
            self._place(placed, self.factory.navigation(placed))
        elif item == words["slicers"]:
            region = self.layout.region("slicers")
            slicer_height = int(region["height"])
            boxes = layout.left_aligned(self.frame, box.x, layout.centred(box, slicer_height), slicer_height, [int(region["width"])] * len(inline))
            for index, (text, slot) in enumerate(zip(inline, boxes, strict=True)):
                self._slicer(index, text, slot)
        elif item == words["banner"]:
            self._attempt(self.report, given["banner"], lambda: self._place(box, self.factory.banner(self.banner)))
        elif item == words["open"]:
            props, links = pbir.names()["properties"], pbir.names()["link_types"]
            targets = field_list(self.spec.get(given["open"]) or [])
            boxes = layout.left_aligned(self.frame, box.x, layout.centred(box, height), height, [int(buttons["width"])] * len(targets))
            for name, slot in zip(targets, boxes, strict=True):
                target = self.context.ids.get(str(name))
                if not target:
                    self.errors.add(self.spec, given["open"], self._texts()["open_unknown"].format(name=self.spec[given["page_name"]], target=name))
                    continue
                link = {props["type"]: pbir.literal(links["page_navigation"]), props["navigation_section"]: pbir.literal(target)}
                self._place(slot, self.factory.button(str(wording["open_button_label"]).format(name=name), link, str(wording["open_button"]).format(name=name)))
        else:
            props, links = pbir.names()["properties"], pbir.names()["link_types"]
            opener = self.context.openers[self.spec[given["page_name"]]]
            link = {props["type"]: pbir.literal(links["page_navigation"]), props["navigation_section"]: pbir.literal(self.context.ids[opener])}
            slot = layout.Box(box.x, layout.centred(box, height), box.width, height)
            self._place(
                slot, self.factory.button(str(wording["back_button"]).format(name=opener), link, str(wording["back_button_tooltip"]).format(name=opener))
            )

    def _title(self, box: layout.Box) -> None:
        subtitle = self._subtitle()
        sizes = [self.factory.text_points(run) for run in ("page_title", "page_subtitle")]
        height = round(box.height * sizes[0] / sum(sizes)) if subtitle else box.height
        self._place(layout.Box(box.x, box.y, box.width, height), self.factory.text_line(self.spec[self._keys()["page_name"]], "page_title"))
        if subtitle:
            self._place(layout.Box(box.x, box.y + height, box.width, box.height - height), self.factory.text_line(subtitle, "page_subtitle"))

    def _subtitle(self) -> str:
        given = self._keys()
        subtitle, limit = str(self.spec.get(given["subtitle"]) or ""), int(self.layout.budgets["subtitle_chars"])
        if len(subtitle) > limit:
            self.errors.add(
                self.spec,
                given["subtitle"],
                self._texts()["subtitle_long"].format(name=self.spec[given["page_name"]], length=len(subtitle), limit=limit),
            )
        return subtitle
