import re

from .... import config
from ....errors import SpecError
from .. import pbir
from ..theme import fill
from .base import Base

SLOTS_PATH = ("report", "slots.yaml")
TMDL_PATH = ("formats", "tmdl.yaml")
RANGE_MODES = tuple(pbir.names()["slicer_mode_values"]["range"])
RELATIVE_MODES = tuple(pbir.names()["slicer_mode_values"]["relative"])


def _stated(objects: dict, name: str, key: str):
    vocab = pbir.names()
    query, forms = vocab["query"], vocab["literals"]
    truth, number = forms["true_value"], forms["number"].format(value="")
    found = None
    for entry in objects.get(name, []):
        value = entry.get(vocab["objects"]["properties"], {}).get(key, {})
        raw = value.get(query["expr"], {}).get(query["literal"], {}).get(query["value"]) if isinstance(value, dict) else None
        if raw is None:
            continue
        found = raw == truth if raw in (truth, forms["false_value"]) else float(raw[:-1]) if raw.endswith(number) else raw.strip(forms["quote"])
    return found


class Slicers(Base):
    def _slicer_words(self, text: str):
        rule = self.rule("slicers")
        syntax = self._values()["slicer"]
        words = syntax["alternation"].join(re.escape(w) for w in rule["modes"])
        match = re.match(syntax["pattern"].format(modes=words), str(text).strip(), re.I)
        if not match:
            raise SpecError(self._texts()["slicer_usage"].format(text=text, modes="|".join(rule["modes"])))
        return rule, match, self.fields.ref(match.group(1))

    def slicer_caption(self, text: str) -> str:
        _, match, ref = self._slicer_words(text)
        return match.group(3) or ref.prop

    def _mode_fits(self, rule: dict, mode: str, field_type: str) -> bool:
        types = config.data(*SLOTS_PATH)["field_types"]
        chosen = rule["modes"].get(mode.lower())
        native = str((chosen.get("mode", "") if isinstance(chosen, dict) else chosen) or "").lower()
        return (
            chosen is not None
            and not (native in RANGE_MODES and field_type == types["text"])
            and not (native in RELATIVE_MODES and field_type != types["date"])
        )

    def slicer(self, text: str, filter_name: str = "", override: dict | None = None) -> tuple[dict, list[dict]]:
        rule, match, ref = self._slicer_words(text)
        texts, types, syntax, vocab = self._texts(), config.data(*SLOTS_PATH)["field_types"], self._values()["slicer"], pbir.names()
        names, props, visual_keys, query_keys = vocab["objects"], vocab["properties"], vocab["visual_config"], vocab["visual_query"]
        override = override or {}
        data_types = config.data(*TMDL_PATH)["data_types"]
        numeric = (data_types["int64"], data_types["double"], data_types["decimal"])
        field_type = types["date"] if ref.type == data_types["datetime"] else types["number"] if ref.type in numeric else types["text"]
        usual = rule["date"] if ref.type == data_types["datetime"] else rule["default"]
        held = override.get("mode")
        if (override.get("field_type") and override["field_type"] != field_type) or (held and not self._mode_fits(rule, held, field_type)):
            override, held = {}, None
        mode = (match.group(2) or held or usual).lower()
        if mode not in rule["modes"]:
            raise SpecError(texts["slicer_mode"].format(text=text, mode=mode, modes=config.listed(rule["modes"])))
        if held and held != mode:
            override = {}
        chosen = rule["modes"][mode]
        styled = chosen if isinstance(chosen, dict) else {"mode": chosen}
        native = str(styled.get("mode", "")).lower()
        if native in RANGE_MODES and field_type == types["text"]:
            raise SpecError(texts["slicer_range"].format(text=text, mode=mode))
        if native in RELATIVE_MODES and field_type != types["date"]:
            raise SpecError(texts["slicer_relative"].format(text=text, mode=mode))
        label = match.group(3) or ref.prop
        if "visual" in styled:
            objects, container = {}, pbir.styled(fill(styled.get("container") or {}, self.theme.values()))
            pbir.properties(container, names["title"]).update({props["show"]: pbir.literal(True), props["text"]: pbir.literal(label)})
        else:
            objects = {names["data"]: [{names["properties"]: {props["mode"]: pbir.literal(styled["mode"])}}], **self._objects("slicer")}
            container = self._container("slicer")
        for key, entries in pbir.styled(fill(styled.get("objects") or {}, self.theme.values())).items():
            pbir.merge_entries(objects, key, entries)
        for key, entries in pbir.styled(fill(override.get("objects") or {}, self.theme.values())).items():
            pbir.merge_entries(objects, key, entries)
        for key, entries in pbir.panel_container(fill(override.get("container") or {}, self.theme.values())).items():
            pbir.merge_entries(container, key, entries)
        if "visual" not in styled:
            pbir.properties(objects, names["header"])[props["text"]] = pbir.literal(label)
        default = syntax["default_filter"]
        filters = (
            [self.fields.filter(default.format(field=match.group(1), value=match.group(4)), filter_name or syntax["filter_name"])] if match.group(4) else []
        )
        visual = {visual_keys["visual_type"]: styled.get("visual", vocab["visual_types"]["slicer"])}
        sync = self.rule("behaviour")["slicers_sync"]
        if sync["enabled"]:
            grouped, keys = self._values()["sync_group"], vocab["sync_group"]
            group = re.sub(grouped["pattern"], grouped["replacement"], grouped["form"].format(entity=ref.entity, prop=ref.prop))
            visual[visual_keys["sync_group"]] = {
                keys["group_name"]: group,
                keys["field_changes"]: bool(sync["field_changes"]),
                keys["filter_changes"]: bool(sync["filter_changes"]),
            }
        visual |= {
            visual_keys["query"]: {query_keys["query_state"]: {vocab["visual_roles"]["values"]: {query_keys["projections"]: [ref.projection()]}}},
            visual_keys["objects"]: objects,
            visual_keys["container_objects"]: container,
        }
        return visual, filters

    def slicer_height(self, visual: dict) -> int | None:
        vocab = pbir.names()
        names, props, visual_keys = vocab["objects"], vocab["properties"], vocab["visual_config"]
        objects, fit = visual.get(visual_keys["objects"], {}), self.theme.fit
        if (
            visual.get(visual_keys["visual_type"]) != vocab["visual_types"]["slicer"]
            or _stated(objects, names["data"], props["mode"]) != vocab["slicer_mode_values"]["dropdown"]
        ):
            return None
        size = props["text_size"]
        header = _stated(objects, names["header"], size) if _stated(objects, names["header"], props["show"]) is not False else 0
        items = _stated(objects, names["items"], size)
        if not isinstance(header, (int, float)) or not isinstance(items, (int, float)):
            return None
        container = visual.get(visual_keys["container_objects"], {})
        padding = sum(v for side in ("top", "bottom") if isinstance(v := _stated(container, names["padding"], props[side]), (int, float)))
        return round(padding + fit["pt_px"] * (header * fit["slicer_header_em"] + items * fit["slicer_input_em"]))
