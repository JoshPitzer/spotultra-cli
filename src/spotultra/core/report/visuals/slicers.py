import re

from .... import config
from ....errors import SpecError
from .. import pbir
from ..theme import fill
from .base import Base

MESSAGES_PATH = ("messages", "core", "report.yaml")
RANGE_MODES = ("between", "before", "after", "lessthan", "greaterthan")
RELATIVE_MODES = ("relative", "relativetime", "relativedatepicker")


def _stated(objects: dict, name: str, key: str):
    found = None
    for entry in objects.get(name, []):
        value = entry.get("properties", {}).get(key, {})
        raw = value.get("expr", {}).get("Literal", {}).get("Value") if isinstance(value, dict) else None
        if raw is None:
            continue
        found = raw == "true" if raw in ("true", "false") else float(raw[:-1]) if raw.endswith("D") else raw.strip("'")
    return found


class Slicers(Base):
    def _slicer_words(self, text: str):
        rule = self.rule("slicers")
        words = "|".join(re.escape(w) for w in rule["modes"])
        match = re.match(r"^(.*?\])\s*(" + words + r")?\s*(?:\"(.*?)\")?\s*(?:=\s*(.+?))?\s*$", str(text).strip(), re.I)
        if not match:
            raise SpecError(f"slicer '{text}': use 'Table[Column] [{'|'.join(rule['modes'])}] [\"Label\"] [= default]'")
        return rule, match, self.fields.ref(match.group(1))

    def slicer_caption(self, text: str) -> str:
        _, match, ref = self._slicer_words(text)
        return match.group(3) or ref.prop

    def _mode_fits(self, rule: dict, mode: str, field_type: str) -> bool:
        chosen = rule["modes"].get(mode.lower())
        native = str((chosen.get("mode", "") if isinstance(chosen, dict) else chosen) or "").lower()
        return chosen is not None and not (native in RANGE_MODES and field_type == "text") and not (native in RELATIVE_MODES and field_type != "date")

    def slicer(self, text: str, filter_name: str = "", override: dict | None = None) -> tuple[dict, list[dict]]:
        rule, match, ref = self._slicer_words(text)
        override = override or {}
        field_type = "date" if ref.type == "dateTime" else "number" if ref.type in ("int64", "double", "decimal") else "text"
        usual = rule["date"] if ref.type == "dateTime" else rule["default"]
        held = override.get("mode")
        if (override.get("field_type") and override["field_type"] != field_type) or (held and not self._mode_fits(rule, held, field_type)):
            override, held = {}, None
        mode = (match.group(2) or held or usual).lower()
        if mode not in rule["modes"]:
            raise SpecError(config.data(*MESSAGES_PATH)["visuals"]["slicer_mode"].format(text=text, mode=mode, modes=config.listed(rule["modes"])))
        if held and held != mode:
            override = {}
        chosen = rule["modes"][mode]
        styled = chosen if isinstance(chosen, dict) else {"mode": chosen}
        native = str(styled.get("mode", "")).lower()
        if native in RANGE_MODES and field_type == "text":
            raise SpecError(f"slicer '{text}': mode '{mode}' needs a date or numeric column; choose a compatible field or a categorical slicer mode")
        if native in RELATIVE_MODES and field_type != "date":
            raise SpecError(f"slicer '{text}': mode '{mode}' needs a date column; choose a compatible field or another slicer mode")
        label = match.group(3) or ref.prop
        if "visual" in styled:
            objects, container = {}, pbir.styled(fill(styled.get("container") or {}, self.theme.values()))
            pbir.properties(container, "title").update(show=pbir.literal(True), text=pbir.literal(label))
        else:
            objects, container = {"data": [{"properties": {"mode": pbir.literal(styled["mode"])}}], **self._objects("slicer")}, self._container("slicer")
        for key, entries in pbir.styled(fill(styled.get("objects") or {}, self.theme.values())).items():
            pbir.merge_entries(objects, key, entries)
        for key, entries in pbir.styled(fill(override.get("objects") or {}, self.theme.values())).items():
            pbir.merge_entries(objects, key, entries)
        for key, entries in pbir.panel_container(fill(override.get("container") or {}, self.theme.values())).items():
            pbir.merge_entries(container, key, entries)
        if "visual" not in styled:
            pbir.properties(objects, "header")["text"] = pbir.literal(label)
        filters = [self.fields.filter(f"{match.group(1)} = {match.group(4)}", filter_name or "default")] if match.group(4) else []
        visual = {"visualType": styled.get("visual", "slicer")}
        sync = self.rule("behaviour")["slicers_sync"]
        if sync["enabled"]:
            group = re.sub(r"[^A-Za-z0-9]+", "_", f"sync_{ref.entity}_{ref.prop}")
            visual["syncGroup"] = {"groupName": group, "fieldChanges": bool(sync["field_changes"]), "filterChanges": bool(sync["filter_changes"])}
        visual |= {
            "query": {"queryState": {"Values": {"projections": [ref.projection()]}}},
            "objects": objects,
            "visualContainerObjects": container,
        }
        return visual, filters

    def slicer_height(self, visual: dict) -> int | None:
        objects, fit = visual.get("objects", {}), self.theme.fit
        if visual.get("visualType") != "slicer" or _stated(objects, "data", "mode") != "Dropdown":
            return None
        header = _stated(objects, "header", "textSize") if _stated(objects, "header", "show") is not False else 0
        items = _stated(objects, "items", "textSize")
        if not isinstance(header, (int, float)) or not isinstance(items, (int, float)):
            return None
        padding = sum(v for side in ("top", "bottom") if isinstance(v := _stated(visual.get("visualContainerObjects", {}), "padding", side), (int, float)))
        return round(padding + fit["pt_px"] * (header * fit["slicer_header_em"] + items * fit["slicer_input_em"]))
