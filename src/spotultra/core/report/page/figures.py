from .... import config
from ....errors import SpecError
from .. import layout, regions
from ..fields import Ref
from .base import Base

REGIONS_PATH = ("report", "regions.yaml")


class Figures(Base):
    def _figure_height(self, region: dict, key: str, items: list, width: int) -> int:
        figures = self._keys()["figures"]
        height = int(region["height"])
        if key == figures and self._with_context(items):
            height += int(region["context_height"])
        lines = self._card_lines(region, width, len(items)) if key == figures and not self._as_strip(items) else 1
        return height * lines + self.frame.gap * (lines - 1)

    def _stack(self, figures: list[tuple[str, list]], y: int, area: layout.Box, height: int) -> int:
        region = self.layout.region("figures")
        if figures and not region:
            self.errors.add(self.spec, figures[0][0], self._texts()["figures_region"].format(name=self.spec[self._keys()["page_name"]]))
            return y
        for key, items in figures:
            y = self._figure_row(region, key, items, y, area, height) + self.frame.gap
        return y

    def _figure_row(self, region: dict, key: str, items: list, y: int, area: layout.Box, height: int) -> int:
        located = self.spec[key] if isinstance(self.spec.get(key), list) else None
        if key == self._keys()["strip"] or self._as_strip(items):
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
            bool(region)
            and region["style"] == config.data(*REGIONS_PATH)["figure_styles"]["strip"]
            and not self._with_context(items)
            and int(limits["strip_min"]) <= len(items) <= int(limits["strip_max"])
        )

    def _card_lines(self, region: dict, width: int, count: int) -> int:
        return layout.lines_for(count, regions.per_line(width, int(region["min_width"]), self.frame.gap))

    @staticmethod
    def _with_context(items: list) -> bool:
        given = Base._keys()
        return any(isinstance(v, dict) and (v.get(given["figure_with"]) or v.get(given["figure_trend"])) for v in items)

    def _card_refs(self, figures: list[tuple[str, list]]) -> list[Ref]:
        given = self._keys()
        options = (given["figure_with"], given["figure_trend"], given["figure_components"])
        refs: list[Ref] = []
        for _, items in figures:
            for item in items:
                text = next(k for k in item if k not in options) if isinstance(item, dict) else item
                try:
                    refs.append(self.factory.fields.ref(text))
                except SpecError:
                    continue
        return refs
