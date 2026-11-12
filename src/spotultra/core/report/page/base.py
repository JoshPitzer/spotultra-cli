from ....errors import SpecError
from ... import specyaml
from .. import layout, pbir, regions
from ..fields import Ref, field_list
from ..regions import Layout
from ..visuals.factory import VisualFactory
from . import context as page_context


class Base:
    def __init__(
        self,
        page_id: str,
        spec: dict,
        factory: VisualFactory,
        banner: dict | None,
        errors: specyaml.Errors,
        report: dict,
        context: page_context.Context,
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

    def _where(self, key: str, index: int) -> tuple:
        located = self.spec[key] if isinstance(self.spec.get(key), list) else None
        return (located, index) if located is not None else (self.spec, key)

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

    def _slot_visuals(self, role: str, ordinal: int, start: int) -> None:
        if self.context.outline:
            self.context.slot_visuals.setdefault(self.id, {})[f"{role}:{ordinal}"] = [item["name"] for item in self.containers[start:]]
