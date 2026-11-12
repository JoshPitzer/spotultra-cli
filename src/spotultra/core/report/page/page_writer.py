from ..fields import field_list
from . import keys as spec_keys
from .body import Body
from .chrome import Chrome
from .control_slots import ControlSlots
from .figures import Figures
from .header_slots import HeaderSlots
from .slicers import Slicers
from .slotted import Slotted


class PageWriter(Slotted, HeaderSlots, ControlSlots, Chrome, Slicers, Figures, Body):
    def build(self) -> tuple[dict, list[dict], list]:
        name = self.spec["name"]
        for key in spec_keys.unknown(self.spec, spec_keys.PAGE_KEYS):
            self.errors.add(self.spec, key, f"page '{name}': unknown key {key}; page keys are {', '.join(sorted(spec_keys.PAGE_KEYS))}" + spec_keys.gone(key))
        if self.spec.get("controls") and not (self.frame.chrome and self.layout.slots):
            self.errors.add(self.spec, "controls", f"page '{name}': control bindings require a template with interpreted control slots")
        if self.spec.get("headers") and not (self.frame.chrome and self.layout.slots):
            self.errors.add(self.spec, "headers", f"page '{name}': header bindings require a template with interpreted header slots")
        figures = [(key, field_list(self.spec[key])) for key in self.spec if key in spec_keys.FIGURE_KEYS and self.spec[key]]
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
