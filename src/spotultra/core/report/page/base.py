from .... import config
from ....errors import SpecError
from ... import specyaml
from .. import layout, pbir, regions
from ..fields import Ref, field_list
from ..regions import Layout
from ..visuals.factory import VisualFactory
from . import context as page_context

MESSAGES_PATH = ("messages", "core", "report.yaml")
SPEC_KEYS_PATH = ("project", "spec-keys.yaml")
VALUES_PATH = ("report", "page.yaml")
SLOTS_PATH = ("report", "slots.yaml")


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

    @staticmethod
    def _texts() -> dict:
        return config.data(*MESSAGES_PATH)["page"]

    @staticmethod
    def _keys() -> dict:
        return config.data(*SPEC_KEYS_PATH)["report.yaml"]

    @staticmethod
    def _values() -> dict:
        return config.data(*VALUES_PATH)

    @staticmethod
    def _slots() -> dict:
        return config.data(*SLOTS_PATH)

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
        return self._values()["ids"]["visual"].format(page_id=self.id, number=len(self.containers) + 1)

    def _place(self, box: layout.Box, visual: dict, filters: list[dict] | None = None, hidden: bool = False) -> str:
        vocab, step = pbir.names(), self._values()["order_step"]
        keys, at, held = vocab["visual"], vocab["position"], vocab["filter_config"]
        n = len(self.containers) + 1
        container = {
            vocab["schema"]["key"]: pbir.schema_url("visual_container"),
            keys["name"]: self._next_name(),
            keys["position"]: {at["x"]: box.x, at["y"]: box.y, at["z"]: n * step, at["width"]: box.width, at["height"]: box.height, at["tab_order"]: n * step},
            keys["visual"]: visual,
        }
        if hidden:
            container[keys["is_hidden"]] = True
        if filters:
            container[held["property"]] = {held["filters"]: filters}
        if box.x < self.frame.margin or box.right > self.frame.right:
            message = self._texts()["margins"].format(name=self.spec[self._keys()["page_name"]], visual=container[keys["name"]], left=box.x, right=box.right)
            self.errors.messages.append(message)
        self.containers.append(container)
        return container[keys["name"]]

    def _page(self) -> dict:
        vocab, given, ids = pbir.names(), self._keys(), self._values()["ids"]
        keys, written, chrome = vocab["page"], vocab["page_values"], self.frame.chrome
        page = {
            vocab["schema"]["key"]: pbir.schema_url("page" if chrome else "tooltip_page"),
            keys["name"]: self.id,
            keys["display_name"]: self.spec[given["page_name"]],
            keys["display_option"]: written["fit_to_page"] if chrome else written["actual_size"],
            keys["height"]: self.frame.height if chrome else min(self.frame.height, self.bottom + self.frame.margin),
            keys["width"]: self.frame.width,
            keys["objects"]: pbir.styled(self.theme.style("page").get("objects") or {}),
        }
        background = self.layout.canvas["background"]
        if chrome and background["image"] != regions.NONE:
            source, props = vocab["image_source"], vocab["properties"]
            image = {
                source["name"]: pbir.literal(str(background["image"])),
                source["url"]: pbir.resource(str(background["image"])),
                source["scaling"]: pbir.literal(str(background["scaling"])),
            }
            shown = {props["image"]: {source["image"]: image}, props["transparency"]: pbir.literal(int(background["transparency"]))}
            pbir.properties(page[keys["objects"]], vocab["objects"]["background"]).update(shown)
        if not chrome:
            page[keys["type"]] = written["tooltip"]
        fields = self.factory.fields
        filters = []
        for i, f in enumerate(field_list(self.spec.get(given["filters"]) or [])):
            self._attempt(self.spec, given["filters"], lambda x=f, n=i: filters.append(fields.filter(x, ids["page_filter"].format(page_id=self.id, index=n))))
        drillthrough = given["drillthrough"]
        if self.spec.get(drillthrough):

            def bind() -> None:
                column = fields.ref(self.spec[drillthrough]).field()
                name, held, kinds = ids["drillthrough"].format(page_id=self.id), vocab["filter"], vocab["filter_values"]
                filters.insert(0, {held["name"]: name, held["field"]: column, held["type"]: kinds["categorical"], held["how_created"]: kinds["drillthrough"]})
                page[keys["page_binding"]] = pbir.drillthrough_binding(self.id, name, column)

            self._attempt(self.spec, drillthrough, bind)
        if filters:
            held = vocab["filter_config"]
            page[held["property"]] = {held["filters"]: filters}
        if self.spec.get(given["hidden"]) or not chrome:
            page[keys["visibility"]] = written["hidden"]
        return page

    def _budget(self, name: str, label: str, figures: int, visuals: int) -> None:
        total, charts = int(self.layout.budgets["page"]), int(self.layout.budgets["visuals"])
        if figures + visuals > total or visuals > charts:
            texts, given = self._texts(), self._keys()
            count = texts["budget_total"].format(count=figures + visuals) if figures + visuals > total else texts["budget_charts"].format(count=visuals)
            limit = total if figures + visuals > total else charts
            self.errors.add(
                self.spec,
                given["visuals"] if visuals else given["figures"],
                texts["budget"].format(name=name, label=label, count=count, limit=limit),
            )

    def _slot_visuals(self, role: str, ordinal: int, start: int) -> None:
        if self.context.outline:
            slot_id, name = self._slots()["slot_id"], pbir.names()["visual"]["name"]
            key = slot_id["form"].format(role=role, separator=slot_id["separator"], ordinal=ordinal)
            self.context.slot_visuals.setdefault(self.id, {})[key] = [item[name] for item in self.containers[start:]]
