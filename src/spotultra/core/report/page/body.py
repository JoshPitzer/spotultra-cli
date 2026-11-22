from .. import layout, pbir
from ..fields import field_list
from . import keys as spec_keys
from .base import Base


class Body(Base):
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
        given, texts = self._keys(), self._texts()
        held = given["visuals"]
        width = visual.get(given["visual_width"], 1) if isinstance(visual, dict) else 1
        located = self.spec[held] if isinstance(self.spec.get(held), list) else self.spec
        key = index if located is not self.spec else held
        if isinstance(width, bool) or not isinstance(width, (int, float)) or width <= 0:
            self.errors.add(located, key, texts["width_positive"].format(name=self.spec[given["page_name"]], width=width))
            return None
        if grid and (not isinstance(width, int) or width > self.frame.columns):
            self.errors.add(located, key, texts["width_columns"].format(name=self.spec[given["page_name"]], columns=self.frame.columns, width=width))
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
        texts = self._texts()
        remedy = texts["overflow_views"] if views else texts["overflow_pages"]
        self.errors.add(
            self.spec,
            self._keys()["visuals"],
            texts["overflow"].format(name=name, label=label, count=count, fit=fit, remedy=remedy),
        )

    def _rows(self, chunks: list[list], y: int, area: layout.Box, fill: bool, hidden: bool = False) -> int:
        if not chunks:
            return y
        given = self._keys()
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
        located = self.spec[given["visuals"]] if isinstance(self.spec.get(given["visuals"]), list) else None
        index = 0
        for chunk, height in zip(chunks, heights, strict=True):
            weights = [float(v.get(given["visual_width"], 1)) if isinstance(v, dict) else 1.0 for v in chunk]
            boxes = layout.split_row(self.frame, y, height, weights, x0=area.x, width=area.width, grid=grid)
            for visual, box in zip(chunk, boxes, strict=True):
                where = (located, index) if located is not None else (self.spec, given["visuals"])
                self._attempt(*where, lambda b=box, x=visual: self._data_visual(b, x, hidden))
                index += 1
            y += height + gap
            self.bottom = max(self.bottom, y - gap)
        return y - gap

    def _data_visual(self, box: layout.Box, spec: dict, hidden: bool, override: dict | None = None) -> None:
        visual, filters, _ = self.factory.data_visual(spec, self._next_name(), self.hover, self.tooltip_page, override)
        self._place(box, visual, filters, hidden)

    def _views(self, views: list, y: int) -> int:
        given, texts = self._keys(), self._texts()
        name, view_name, view_visuals = given["page_name"], given["view_name"], given["view_visuals"]
        labels = []
        for i, view in enumerate(views):
            if not isinstance(view, dict) or not view.get(view_name) or not view.get(view_visuals):
                self.errors.add(views, i, texts["view_needs"].format(name=self.spec[name]))
                return y
            for key in spec_keys.unknown(view, spec_keys.VIEW_KEYS):
                self.errors.add(view, key, texts["view_key"].format(name=self.spec[name], view=view[view_name], key=key) + spec_keys.gone(key))
            labels.append(str(view[view_name]))
        most = int(self.factory.rule("limits")["views"])
        if len(views) > most:
            self.errors.add(self.spec, given["views"], texts["views_limit"].format(name=self.spec[name], count=len(views), most=most))
        height = int(self.layout.buttons["height"])
        wording = self.theme.style("wording")
        buttons: list[tuple[str, str]] = []
        boxes = layout.split_row(self.frame, y, height, [1.0] * len(labels), x0=self.body.x, width=self.body.width)
        vocab, ids = pbir.names(), self._values()["ids"]
        props, links = vocab["properties"], vocab["link_types"]
        for i, (label, box) in enumerate(zip(labels, boxes, strict=True)):
            link = {props["type"]: pbir.literal(links["bookmark"]), props["bookmark"]: pbir.literal(ids["view"].format(page_id=self.id, number=i + 1))}
            off = self._place(box, self.factory.button(label, link, str(wording["view_button"]).format(label=label)), hidden=i == 0)
            on = self._place(box, self.factory.button(label, link, str(wording["view_button_active"]).format(label=label), active=True), hidden=i != 0)
            buttons.append((off, on))
        top = y + height + self.frame.gap
        members: list[list[str]] = []
        bottom = top
        figures = sum(len(field_list(self.spec[key])) for key in spec_keys.FIGURE_KEYS if self.spec.get(key))
        for i, (view, label) in enumerate(zip(views, labels, strict=True)):
            visuals = list(field_list(view[view_visuals]))
            before = len(self.containers)
            chunks = self._chunks(visuals, self.body.width)
            if chunks is None:
                return y
            fit = self._capacity(self.body.bottom - top, figures)
            if len(self._groups(chunks, self._rows_fit(self.body.bottom - top), fit)) > 1:
                self._overflow(self.spec[name], texts["view_label"].format(label=label), len(visuals), fit, True)
            else:
                bottom = max(bottom, self._rows(chunks, top, self.body, fill=True, hidden=i > 0))
            self._budget(self.spec[name], texts["view_label"].format(label=label), figures, len(visuals))
            members.append([c[vocab["visual"]["name"]] for c in self.containers[before:]])
        for i, label in enumerate(labels):
            shown = [*members[i], buttons[i][1], *(buttons[j][0] for j in range(len(labels)) if j != i)]
            hidden = [*(n for j, names in enumerate(members) if j != i for n in names), buttons[i][0], *(buttons[j][1] for j in range(len(labels)) if j != i)]
            self.context.bookmarks.append(pbir.bookmark(ids["view"].format(page_id=self.id, number=i + 1), label, self.id, shown, hidden))
        return bottom
