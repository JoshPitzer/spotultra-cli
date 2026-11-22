from .... import config
from ....errors import SpecError
from .. import headers, layout, slots, text_metrics
from ..theme import fill
from .base import Base

HEADERS_PATH = ("report", "headers.yaml")
PBIR_PATH = ("formats", "pbir.yaml")


class HeaderSlots(Base):
    def _headers(self, found: list[slots.Slot]) -> list[slots.Slot]:
        given, texts, text = self._keys(), self._texts(), config.data(*HEADERS_PATH)["item_kinds"]["text"]
        held = slots.of(found, self._slots()["roles"]["header"])
        key = given["headers"]
        bindings = self.spec.get(key, {})
        if not isinstance(bindings, dict):
            self.errors.add(self.spec, key, texts["headers_mapping"])
            return held
        known = {item["id"] for slot in held for item in slot.header.get("items", []) if item.get("kind") == text and "intent" in item.get("content", {})}
        for identity, binding in bindings.items():
            if identity not in known:
                self.errors.add(self.spec, key, texts["header_unknown"].format(identity=identity))
            for problem in headers.binding_problems(binding):
                self.errors.add(bindings, identity, texts["header_problem"].format(identity=identity, problem=problem))
        for ordinal, slot in enumerate(held, 1):
            placed = len(self.containers)
            problems = headers.definition_problems(slot.header)
            if problems:
                for problem in problems:
                    self.errors.add(self.spec, key, problem)
                continue
            try:
                appearance = {
                    "surface": fill(slot.header["surface"], self.theme.values()),
                    "items": [{**item, "style": fill(item["style"], self.theme.values())} if item["kind"] == text else item for item in slot.header["items"]],
                }
            except SpecError as error:
                self.errors.add(self.spec, key, str(error))
                continue
            problems = headers.definition_problems(appearance)
            if problems:
                for problem in problems:
                    self.errors.add(self.spec, key, problem)
                continue
            self._place(slot.box, headers.surface(appearance["surface"]))
            for item in appearance["items"]:
                self._attempt(self.spec, key, lambda item=item: self._header_item(item, bindings))
            self._slot_visuals(slot.role, ordinal, placed)
        return held

    def _header_item(self, item: dict, bindings: dict) -> None:
        text, ref = None, None
        texts, kind = self._texts(), config.data(*HEADERS_PATH)["item_kinds"]["text"]
        if item["kind"] == kind:
            content = item["content"]
            if "text" in content:
                text = content["text"]
            else:
                binding = bindings.get(item["id"], content["binding"])
                problems = headers.binding_problems(binding)
                if problems:
                    raise SpecError(texts["header_binding"].format(id=item["id"], problems=config.listed(problems)))
                if binding is None:
                    if not self.context.outline:
                        raise SpecError(texts["header_unbound"].format(id=item["id"], intent=content["intent"]))
                    text = content["preview"]
                    note = texts["header_sample"].format(id=item["id"])
                    if note not in self.factory.notes:
                        self.factory.notes.append(note)
                else:
                    ref = self.factory.fields.ref(binding)
                    if ref.kind != config.data(*PBIR_PATH)["query"]["measure"]:
                        raise SpecError(texts["header_column"].format(id=item["id"]))
        left, top, right, bottom = item["box"]
        if item["kind"] == kind:
            lines = 1 if text is None else text.count("\n") + 1
            size = item["style"][config.data(*PBIR_PATH)["text_style"]["font_size"]]
            top, bottom = text_metrics.line_room(top, bottom, size, lines, self.frame.height)
        self._place(layout.Box(left, top, right - left, bottom - top), headers.child(item, text, ref))
