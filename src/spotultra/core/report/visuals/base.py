from ....errors import SpecError
from .. import pbir
from ..fields import Fields
from ..theme import Theme


class Base:
    def __init__(
        self,
        theme: Theme,
        fields: Fields,
        registry: dict[str, dict],
        rules: dict | None = None,
        palette_members: dict | None = None,
        catalog_defaults: dict | None = None,
        catalog_components: dict | None = None,
        visual_authoring: dict | None = None,
    ):
        self.theme, self.fields, self.registry, self.rules = theme, fields, registry, rules or {}
        self.palette_members = palette_members or {}
        self.catalog_defaults = catalog_defaults or {}
        self.catalog_components = catalog_components or {}
        self.visual_authoring = visual_authoring or {}
        self.notes: list[str] = []

    def kinds(self) -> set[str]:
        return set(self.registry) | {"text", "catalog_component"}

    def rule(self, section: str) -> dict:
        value = self.rules.get(section)
        if not isinstance(value, dict):
            raise SpecError(f"rules.yaml has no `{section}` section")
        return value

    def _style_of(self, kind: str) -> dict:
        return self.theme.style(kind)

    def _objects(self, kind: str) -> dict:
        return pbir.styled(self._style_of(kind).get("objects") or {})

    def _grid_objects(self) -> dict:
        themed = (self.theme.power_bi_theme().get("visualStyles") or {}).get("tableEx", {}).get("*", {})
        objects = {
            kind: [{"properties": self._theme_properties(properties)} for properties in themed[kind]]
            for kind in ("columnHeaders", "values", "grid")
            if isinstance(themed.get(kind), list)
        }
        for kind, entries in self._objects("grid").items():
            pbir.merge_entries(objects, kind, entries)
        return objects

    @staticmethod
    def _theme_properties(node):
        if isinstance(node, dict):
            if set(node) == {"solid"} and isinstance(node["solid"], dict) and set(node["solid"]) == {"color"}:
                return pbir.solid(node["solid"]["color"])
            return {key: value if key == "selector" else Base._theme_properties(value) for key, value in node.items()}
        if isinstance(node, list):
            return [Base._theme_properties(value) for value in node]
        return pbir.literal(node)

    def _container(self, kind: str = "container", title: str | None = None) -> dict:
        section = self._style_of(kind)
        raw = (section.get("container") if kind != "container" else section) or {}
        out = pbir.styled(raw)
        if title is not None and kind != "container" and "subTitle" not in raw and "subTitle" in (self._style_of("container") or {}):
            out["subTitle"] = pbir.styled(self._style_of("container")["subTitle"])
        if title is not None:
            shown = bool(title) and bool(self.rule("behaviour")["visual_titles"])
            pbir.properties(out, "title").update({"show": pbir.literal(shown)} | ({"text": pbir.literal(title)} if shown else {}))
        return out
