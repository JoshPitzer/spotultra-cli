import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from ...errors import SpecError
from .. import specyaml
from ..model.semantic import Model
from . import layout, pbir
from . import theme as theme_mod
from .fields import Fields, Ref, field_list
from .theme import Theme
from .visuals import VisualFactory

NULL_MODEL_ID = "00000000-0000-0000-0000-000000000000"
_ROW_KINDS = ("slicers", "cards", "strip", "visuals")
_PAGE_KEYS = {"name", "subtitle", "filters", "rows", "views", "drillthrough", "hidden", "open", "tooltip", "headline"}


def load(path: Path) -> dict:
    spec = specyaml.load(Path(path)) or {}
    if not isinstance(spec, dict) or not spec.get("pages"):
        raise SpecError(f"{path}: needs `pages`")
    return spec


@dataclass
class Context:
    ids: dict[str, str] = field(default_factory=dict)
    openers: dict[str, str] = field(default_factory=dict)
    bookmarks: list[dict] = field(default_factory=list)
    shown: set[str] = field(default_factory=set)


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
        self.containers: list[dict] = []
        self.hover: list[Ref] = []
        self.tooltip_page = f"{page_id}_tip" if spec.get("tooltip") else None
        self.has_footer = frame.chrome and bool(banner or spec.get("open") or spec["name"] in context.openers)
        self.limit = layout.content_bottom(self.theme, frame, self.has_footer)
        self.bottom = layout.first_row_y(self.theme, frame)

    def build(self) -> tuple[dict, list[dict]]:
        unknown = specyaml.unknown_keys(self.spec, _PAGE_KEYS)
        if unknown:
            self.errors.add(self.spec, unknown[0], f"page '{self.spec['name']}': unknown key {unknown[0]}; page keys are {', '.join(sorted(_PAGE_KEYS))}")
        rows = list(field_list(self.spec.get("rows") or []))
        views = self.spec.get("views") or []
        self.hover = self._card_refs(rows, views)
        y = layout.first_row_y(self.theme, self.frame)
        if self.frame.chrome:
            y = self._header(rows)
        for i, row in enumerate(rows):
            y = self._row(row, y, rows, i, fill=not views and i == len(rows) - 1) + self.frame.gap
        if views:
            y = self._views(views, y)
        if self.has_footer:
            self._footer()
        self._budget(rows, views)
        return self._page(), self.containers

    def _header(self, rows: list) -> int:
        inline = []
        arrangement = self.theme.layout
        if (
            arrangement["slicers"] == "header"
            and rows
            and isinstance(rows[0], dict)
            and "slicers" in rows[0]
            and len(field_list(rows[0]["slicers"])) <= self.theme.size("inline_slicers")
        ):
            inline = field_list(rows.pop(0)["slicers"])
        title_box, slicer_boxes = layout.header(self.theme, self.frame, len(inline))
        if arrangement["navigation"] == "header":
            pages = max(len(self.context.shown), 1)
            width = min(pages * self.theme.size("button_width"), self.frame.content_width // 2)
            box = layout.right_aligned(self.frame, slicer_boxes[0].y if slicer_boxes else title_box.y, self.theme.size("view_button_height"), [width])[0]
            title_box = layout.Box(title_box.x, title_box.y, box.x - self.frame.gap - title_box.x, title_box.height)
            self._place(box, self.factory.navigation())
        subtitle, limit = str(self.spec.get("subtitle") or ""), self.theme.size("subtitle_chars")
        if len(subtitle) > limit:
            self.errors.add(
                self.spec,
                "subtitle",
                f"page '{self.spec['name']}': subtitle is {len(subtitle)} characters, the header fits {limit}: one line naming the scope; "
                "the date basis belongs in measure descriptions and visual titles",
            )
        self._place(title_box, self.factory.title_block(self.spec["name"], self.spec.get("subtitle")))
        for box, text in zip(slicer_boxes, inline, strict=True):
            self._attempt(self.spec, "rows", lambda b=box, x=text: self._place(b, *self.factory.slicer(x, f"{self.id}_s{self._next_name()}")))
        y = layout.first_row_y(self.theme, self.frame)
        if self.spec.get("headline"):
            box = layout.split_row(self.frame, y, self.theme.size("headline_height"), [1.0])[0]
            self._attempt(self.spec, "headline", lambda b=box: self._place(b, self.factory.headline(str(self.spec["headline"]))))
            y = box.bottom + self.frame.gap
        return y

    def _card_refs(self, rows: list, views: list) -> list[Ref]:
        refs: list[Ref] = []
        for row in [*rows, *(r for v in views if isinstance(v, dict) for r in field_list(v.get("rows") or []))]:
            if isinstance(row, dict) and ("cards" in row or "strip" in row):
                for item in field_list(row.get("cards") or row["strip"]):
                    text = next(k for k in item if k not in ("with", "trend")) if isinstance(item, dict) else item
                    try:
                        refs.append(self.factory.fields.ref(text))
                    except SpecError:
                        continue
        return refs

    def _row(self, row, y: int, rows: list, index: int, hidden: bool = False, fill: bool = False) -> int:
        kind = next((k for k in _ROW_KINDS if k in row), None) if isinstance(row, dict) else None
        if not kind:
            message = f"page '{self.spec['name']}': each row needs one of {', '.join(_ROW_KINDS)}"
            stray = next((k for k in row if k in _PAGE_KEYS), None) if isinstance(row, dict) else None
            if stray:
                message += f"; `{stray}` is a page key: move it up a level, beside `rows`"
            if isinstance(row, specyaml.Mapping):
                self.errors.add(row, None, message)
            else:
                self.errors.add(rows, index, message)
            return y
        items = field_list(row[kind])
        default = (
            self.theme.row_height("cards" if kind == "strip" else kind)
            if self.frame.chrome
            else self.theme.tooltip_row_height("cards" if kind == "strip" else kind)
        )
        if fill and kind == "visuals" and "height" not in row and self.limit - y >= int(default * self.theme.ratio("row_fill_min")):
            default = self.limit - y
        if kind == "cards" and any(isinstance(v, dict) and (v.get("with") or v.get("trend")) for v in items):
            default += self.theme.size("card_context_height")
        height = int(row.get("height", default))
        lines = layout.card_lines(self.theme, self.frame, len(items)) if kind == "cards" else 1
        total = height * lines + self.frame.gap * (lines - 1)
        if y + total > self.limit:
            self.errors.add(
                rows,
                index,
                f"page '{self.spec['name']}': row {index + 1} ends at {y + total} px and the canvas ends at {self.limit} px "
                f"({max(self.limit - y, 0)} px were left for it); rather than shrinking rows, "
                "move detail into a view, a tooltip page or a page reached by `open`",
            )
        located = row[kind] if isinstance(row[kind], list) else None
        if kind == "cards" and self.theme.layout["cards"] == "band" and self._band_fits(items):
            kind = "strip"
        if kind == "strip":
            box = layout.split_row(self.frame, y, height, [1.0])[0]
            self._attempt(row, kind, lambda b=box: self._place(b, self.factory.strip(items, b.width), hidden=hidden))
            self.bottom = max(self.bottom, y + height)
            return y + height
        per_line = -(-len(items) // lines)
        grid = kind == "visuals" and self.frame.columns > 0
        if kind == "slicers" and self.frame.chrome and self.theme.layout["slicers"] == "row":
            pad = self.theme.size("band_padding")
            self._place(layout.Box(self.frame.margin, y - pad, self.frame.content_width, total + 2 * pad), self.factory.band(), hidden=hidden)
        for i, item in enumerate(items):
            line, column = divmod(i, per_line)
            chunk = items[line * per_line : (line + 1) * per_line]
            weights = self._widths(chunk, grid, rows, index) if kind == "visuals" else [1.0] * len(chunk)
            if weights is None:
                return y
            box = layout.split_row(self.frame, y + line * (height + self.frame.gap), height, weights, grid=grid)[column]
            where = (located, i) if located is not None else (row, kind)
            if kind == "slicers":
                self._attempt(*where, lambda b=box, x=item: self._place(b, *self.factory.slicer(x, f"{self.id}_s{self._next_name()}"), hidden=hidden))
            elif kind == "cards":
                self._attempt(*where, lambda b=box, x=item: self._place(b, self.factory.card(x, b.width), hidden=hidden))
            else:
                self._attempt(*where, lambda b=box, x=item: self._data_visual(b, x, hidden))
        self.bottom = max(self.bottom, y + total)
        return y + total

    def _band_fits(self, items: list) -> bool:
        limits = self.factory.rule("limits")
        plain = not any(isinstance(v, dict) and (v.get("with") or v.get("trend")) for v in items)
        return plain and int(limits["strip_min"]) <= len(items) <= int(limits["strip_max"])

    def _data_visual(self, box: layout.Box, spec: dict, hidden: bool) -> None:
        visual, filters, _ = self.factory.data_visual(spec, self._next_name(), self.hover, self.tooltip_page)
        self._place(box, visual, filters, hidden)

    def _views(self, views: list, y: int) -> int:
        labels = []
        for i, view in enumerate(views):
            if not isinstance(view, dict) or not view.get("name") or not view.get("rows"):
                self.errors.add(views, i, f"page '{self.spec['name']}': each view needs `name` and `rows`")
                return y
            labels.append(str(view["name"]))
        most = int(self.factory.rule("limits")["views"])
        if len(views) > most:
            self.errors.add(self.spec, "views", f"page '{self.spec['name']}': {len(views)} views; keep to {most} or split the page")
        height = self.theme.size("view_button_height")
        wording = self.theme.style("wording")
        buttons: list[tuple[str, str]] = []
        for i, (label, box) in enumerate(zip(labels, layout.split_row(self.frame, y, height, [1.0] * len(labels)), strict=True)):
            link = {"type": pbir.literal("Bookmark"), "bookmark": pbir.literal(f"{self.id}_view{i + 1}")}
            off = self._place(box, self.factory.button(label, link, str(wording["view_button"]).format(label=label)), hidden=i == 0)
            on = self._place(box, self.factory.button(label, link, str(wording["view_button_active"]).format(label=label), active=True), hidden=i != 0)
            buttons.append((off, on))
        top = y + height + self.frame.gap
        members: list[list[str]] = []
        bottom = top
        for i, view in enumerate(views):
            rows = field_list(view["rows"])
            before = len(self.containers)
            yy = top
            for j, row in enumerate(rows):
                yy = self._row(row, yy, rows, j, hidden=i > 0, fill=j == len(rows) - 1) + self.frame.gap
            members.append([c["name"] for c in self.containers[before:]])
            bottom = max(bottom, yy)
        for i, label in enumerate(labels):
            shown = [*members[i], buttons[i][1], *(buttons[j][0] for j in range(len(labels)) if j != i)]
            hidden = [*(n for j, names in enumerate(members) if j != i for n in names), buttons[i][0], *(buttons[j][1] for j in range(len(labels)) if j != i)]
            self.context.bookmarks.append(pbir.bookmark(f"{self.id}_view{i + 1}", label, self.id, shown, hidden))
        return bottom

    def _footer(self) -> None:
        y, height, width = layout.footer_y(self.theme, self.frame), self.theme.size("footer_height"), self.theme.size("button_width")
        buttons = []
        wording = self.theme.style("wording")
        for name in field_list(self.spec.get("open") or []):
            target = self.context.ids.get(str(name))
            if not target:
                self.errors.add(self.spec, "open", f"page '{self.spec['name']}': open names page '{name}', which is not in this report")
                continue
            buttons.append(
                (
                    str(wording["open_button_label"]).format(name=name),
                    {"type": pbir.literal("PageNavigation"), "navigationSection": pbir.literal(target)},
                    str(wording["open_button"]).format(name=name),
                )
            )
        opener = self.context.openers.get(self.spec["name"])
        if opener:
            buttons.append(
                (
                    str(wording["back_button"]).format(name=opener),
                    {"type": pbir.literal("PageNavigation"), "navigationSection": pbir.literal(self.context.ids[opener])},
                    str(wording["back_button_tooltip"]).format(name=opener),
                )
            )
        boxes = layout.right_aligned(self.frame, y, height, [width] * len(buttons))
        if self.banner:
            banner_right = boxes[0].x - self.frame.gap if boxes else self.frame.right
            self._attempt(
                self.report,
                "banner",
                lambda: self._place(layout.Box(self.frame.margin, y, banner_right - self.frame.margin, height), self.factory.banner(self.banner)),
            )
        for (label, link, tooltip), box in zip(buttons, boxes, strict=True):
            self._place(box, self.factory.button(label, link, tooltip))

    def _budget(self, rows: list, views: list) -> None:
        def shown(items: list, kinds: tuple[str, ...]) -> int:
            return sum(len(field_list(r[k])) for r in items if isinstance(r, dict) for k in kinds if k in r)

        total, charts = self.theme.size("page_budget"), self.theme.size("visual_budget")
        for where, key, label, extra in (
            [(self.spec, "rows", "", [])]
            if not views
            else [(views, i, f", view '{v.get('name')}'", field_list(v.get("rows") or [])) for i, v in enumerate(views) if isinstance(v, dict)]
        ):
            items = [*rows, *extra]
            tiles, visuals = shown(items, ("cards", "visuals")) + sum("strip" in r for r in items if isinstance(r, dict)), shown(items, ("visuals",))
            if tiles > total or visuals > charts:
                count = f"{tiles} cards and visuals" if tiles > total else f"{visuals} charts and tables"
                limit = total if tiles > total else charts
                self.errors.add(
                    where,
                    key,
                    f"page '{self.spec['name']}'{label}: {count} on one canvas, the limit is {limit}; "
                    "keep the headline cards in `rows` and group the rest into `views`, or move detail to a page reached by `open`",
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

    def _widths(self, chunk: list, grid: bool, rows: list, index: int) -> list[float] | None:
        weights: list[float] = []
        for v in chunk:
            width = v.get("width", 1) if isinstance(v, dict) else 1
            if isinstance(width, bool) or not isinstance(width, (int, float)) or width <= 0:
                self.errors.add(rows, index, f"page '{self.spec['name']}': `width` must be a number above zero, not {width!r}")
                return None
            if grid and (not isinstance(width, int) or width > self.frame.columns):
                self.errors.add(rows, index, f"page '{self.spec['name']}': `width` is a whole number of columns from 1 to {self.frame.columns}, not {width!r}")
                return None
            weights.append(float(width))
        if grid and sum(weights) > self.frame.columns:
            self.errors.add(
                rows, index, f"page '{self.spec['name']}': the row spans {int(sum(weights))} columns and the template's grid has {self.frame.columns}"
            )
            return None
        return weights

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


def override(spec: dict, project_theme: dict | None = None) -> dict:
    out = theme_mod.merged(dict(project_theme or {}), spec.get("theme") if isinstance(spec.get("theme"), dict) else None)
    if "size" in spec:
        size = spec["size"]
        if not (isinstance(size, list) and len(size) == 2 and all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in size)):
            raise SpecError("size: two whole numbers, width and height in pixels, e.g. [1280, 720]")
        out["layout"] = {**out.get("layout", {}), "width": size[0], "height": size[1]}
    return out


def write(spec: dict, model: Model, out_dir: Path, library: dict, data_source: str, model_id: str | None = None, spec_path: Path | None = None) -> dict:
    theme = Theme.from_data(library["theme"], override(spec), library["power-bi-theme"], library["styles"])
    factory = VisualFactory(theme, Fields(model), library["visuals"], library.get("rules"))
    banner = {"measure": spec["banner"]} if isinstance(spec.get("banner"), str) else spec.get("banner")
    root = Path(out_dir) / f"{spec.get('name', model.name)}.Report"
    if root.exists():
        shutil.rmtree(root)
    _write_static(root, theme, model, data_source, model_id or NULL_MODEL_ID, factory.rule("behaviour")["report"])
    pages_dir = root / "definition" / "pages"
    errors = specyaml.Errors(spec_path)
    pages = [(i, p) for i, p in enumerate(spec["pages"]) if isinstance(p, dict) and p.get("name")]
    for i, p in enumerate(spec["pages"]):
        if not isinstance(p, dict) or not p.get("name"):
            errors.add(spec["pages"], i, "each page needs `name`")
    context = Context({p["name"]: _page_id(i, p["name"]) for i, p in pages})
    context.shown = {context.ids[p["name"]] for _, p in pages if not p.get("hidden")}
    for _, p in pages:
        for target in field_list(p.get("open") or []):
            context.openers.setdefault(str(target), p["name"])
    order, count = [], 0
    for i, page_spec in pages:
        page_id = _page_id(i, page_spec["name"])
        page, containers = PageWriter(page_id, page_spec, factory, banner, errors, spec, context, layout.page_frame(theme)).build()
        count += _emit(pages_dir, page_id, page, containers, order)
        if page_spec.get("tooltip"):
            tip_spec = {"name": str(theme.style("wording")["tooltip_page"]).format(name=page_spec["name"]), "rows": page_spec["tooltip"]}
            tip, tip_containers = PageWriter(f"{page_id}_tip", tip_spec, factory, None, errors, spec, context, layout.tooltip_frame(theme)).build()
            count += _emit(pages_dir, f"{page_id}_tip", tip, tip_containers, order)
    errors.check()
    _json(pages_dir / "pages.json", {"$schema": f"{pbir.SCHEMA}/pagesMetadata/1.0.0/schema.json", "pageOrder": order, "activePageName": order[0]})
    for bookmark in context.bookmarks:
        _json(root / "definition" / "bookmarks" / f"{bookmark['name']}.bookmark.json", bookmark)
    if context.bookmarks:
        items = [{"name": b["name"]} for b in context.bookmarks]
        _json(root / "definition" / "bookmarks" / "bookmarks.json", {"$schema": f"{pbir.SCHEMA}/bookmarksMetadata/1.0.0/schema.json", "items": items})
    return {"folder": root, "pages": len(order), "visuals": count, "bookmarks": len(context.bookmarks), "warnings": list(factory.notes)}


def _page_id(index: int, name: str) -> str:
    return f"p{index + 1:02d}_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:30]


def _emit(pages_dir: Path, page_id: str, page: dict, containers: list[dict], order: list[str]) -> int:
    _json(pages_dir / page_id / "page.json", page)
    for c in containers:
        _json(pages_dir / page_id / "visuals" / c["name"] / "visual.json", c)
    order.append(page_id)
    return len(containers)


def _write_static(root: Path, theme: Theme, model: Model, data_source: str, model_id: str, report: dict) -> None:
    theme_file = f"{theme.name}.json"
    _json(root / "StaticResources" / "RegisteredResources" / theme_file, theme.power_bi_theme() | {"name": theme_file})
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
            "resourcePackages": [
                {"name": "RegisteredResources", "type": "RegisteredResources", "items": [{"name": theme_file, "path": theme_file, "type": "CustomTheme"}]}
            ],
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
