from .... import config
from ..fields import field_list
from . import keys as spec_keys
from .body import Body
from .chrome import Chrome
from .control_slots import ControlSlots
from .figures import Figures
from .header_slots import HeaderSlots
from .slicers import Slicers
from .slotted import Slotted

REGIONS_PATH = ("report", "regions.yaml")


class PageWriter(Slotted, HeaderSlots, ControlSlots, Chrome, Slicers, Figures, Body):
    def build(self) -> tuple[dict, list[dict], list]:
        given, texts = self._keys(), self._texts()
        name = self.spec[given["page_name"]]
        for key in spec_keys.unknown(self.spec, spec_keys.PAGE_KEYS):
            self.errors.add(self.spec, key, texts["page_key"].format(name=name, key=key, keys=", ".join(sorted(spec_keys.PAGE_KEYS))) + spec_keys.gone(key))
        if self.spec.get(given["controls"]) and not (self.frame.chrome and self.layout.slots):
            self.errors.add(self.spec, given["controls"], texts["controls_template"].format(name=name))
        if self.spec.get(given["headers"]) and not (self.frame.chrome and self.layout.slots):
            self.errors.add(self.spec, given["headers"], texts["headers_template"].format(name=name))
        figures = [(key, field_list(self.spec[key])) for key in self.spec if key in spec_keys.FIGURE_KEYS and self.spec[key]]
        visuals = list(field_list(self.spec.get(given["visuals"]) or []))
        views = list(self.spec.get(given["views"]) or [])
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
                overflow = config.data(*REGIONS_PATH)["body_overflow"]
                policy = str(self.layout.body["overflow"]) if not views else overflow["builder"]
                if policy == overflow["views"]:
                    groups = self._groups(chunks, self._rows_fit(room - buttons), self._capacity(room - buttons, count))
                    wording = str(self.theme.style("wording")["overflow_view"])
                    views = [
                        {given["view_name"]: wording.format(n=i + 1), given["view_visuals"]: [v for chunk in group for v in chunk]}
                        for i, group in enumerate(groups)
                    ]
                    chunks, shown = [], 0
                elif policy == overflow["pages"]:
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
