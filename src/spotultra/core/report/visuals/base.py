from .... import config
from ....errors import SpecError
from .. import pbir
from ..fields import Fields
from ..theme import Theme

MESSAGES_PATH = ("messages", "core", "report.yaml")
SPEC_KEYS_PATH = ("project", "spec-keys.yaml")
VALUES_PATH = ("report", "visuals.yaml")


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

    @staticmethod
    def _texts() -> dict:
        return config.data(*MESSAGES_PATH)["visuals"]

    @staticmethod
    def _keys() -> dict:
        return config.data(*SPEC_KEYS_PATH)["report.yaml"]

    @staticmethod
    def _values() -> dict:
        return config.data(*VALUES_PATH)

    def kinds(self) -> set[str]:
        given = self._keys()
        return set(self.registry) | {given[name] for name in given["reserved_kinds"]}

    def rule(self, section: str) -> dict:
        value = self.rules.get(section)
        if not isinstance(value, dict):
            raise SpecError(self._texts()["rules_section"].format(section=section))
        return value

    def _style_of(self, kind: str) -> dict:
        return self.theme.style(kind)

    def _objects(self, kind: str) -> dict:
        return pbir.styled(self._style_of(kind).get("objects") or {})

    def _grid_objects(self) -> dict:
        vocab = pbir.names()
        names, styles, entry = vocab["objects"], vocab["theme"], vocab["objects"]["properties"]
        themed = (self.theme.power_bi_theme().get(styles["visual_styles"]) or {}).get(vocab["visual_types"]["table"], {}).get(styles["all_styles"], {})
        objects = {
            kind: [{entry: self._theme_properties(properties)} for properties in themed[kind]]
            for kind in (names[name] for name in ("column_headers", "values", "grid"))
            if isinstance(themed.get(kind), list)
        }
        for kind, entries in self._objects("grid").items():
            pbir.merge_entries(objects, kind, entries)
        return objects

    @staticmethod
    def _theme_properties(node):
        vocab = pbir.names()
        solid, color = vocab["fill"]["solid"], vocab["fill"]["color"]
        if isinstance(node, dict):
            if set(node) == {solid} and isinstance(node[solid], dict) and set(node[solid]) == {color}:
                return pbir.solid(node[solid][color])
            selector = vocab["objects"]["selector"]
            return {key: value if key == selector else Base._theme_properties(value) for key, value in node.items()}
        if isinstance(node, list):
            return [Base._theme_properties(value) for value in node]
        return pbir.literal(node)

    def _container(self, kind: str = "container", title: str | None = None) -> dict:
        vocab = pbir.names()
        names, props = vocab["objects"], vocab["properties"]
        subtitle = names["subtitle"]
        section = self._style_of(kind)
        raw = (section.get("container") if kind != "container" else section) or {}
        out = pbir.styled(raw)
        if title is not None and kind != "container" and subtitle not in raw and subtitle in (self._style_of("container") or {}):
            out[subtitle] = pbir.styled(self._style_of("container")[subtitle])
        if title is not None:
            shown = bool(title) and bool(self.rule("behaviour")["visual_titles"])
            pbir.properties(out, names["title"]).update({props["show"]: pbir.literal(shown)} | ({props["text"]: pbir.literal(title)} if shown else {}))
        return out
