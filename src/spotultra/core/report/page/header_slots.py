from .... import config
from ....errors import SpecError
from .. import headers, layout, slots, text_metrics
from ..theme import fill
from .base import Base

MESSAGES_PATH = ("messages", "core", "report.yaml")


class HeaderSlots(Base):
    def _headers(self, found: list[slots.Slot]) -> list[slots.Slot]:
        held = slots.of(found, "header")
        bindings = self.spec.get("headers", {})
        if not isinstance(bindings, dict):
            self.errors.add(self.spec, "headers", "headers must map interpreted dynamic text ids to measure names")
            return held
        known = {item["id"] for slot in held for item in slot.header.get("items", []) if item.get("kind") == "text" and "intent" in item.get("content", {})}
        for identity, binding in bindings.items():
            if identity not in known:
                self.errors.add(self.spec, "headers", f"header binding {identity!r} does not name dynamic text in the template")
            for problem in headers.binding_problems(binding):
                self.errors.add(bindings, identity, f"header {identity!r}: {problem}")
        for ordinal, slot in enumerate(held, 1):
            placed = len(self.containers)
            problems = headers.definition_problems(slot.header)
            if problems:
                for problem in problems:
                    self.errors.add(self.spec, "headers", problem)
                continue
            try:
                appearance = {
                    "surface": fill(slot.header["surface"], self.theme.values()),
                    "items": [{**item, "style": fill(item["style"], self.theme.values())} if item["kind"] == "text" else item for item in slot.header["items"]],
                }
            except SpecError as error:
                self.errors.add(self.spec, "headers", str(error))
                continue
            problems = headers.definition_problems(appearance)
            if problems:
                for problem in problems:
                    self.errors.add(self.spec, "headers", problem)
                continue
            self._place(slot.box, headers.surface(appearance["surface"]))
            for item in appearance["items"]:
                self._attempt(self.spec, "headers", lambda item=item: self._header_item(item, bindings))
            self._slot_visuals(slot.role, ordinal, placed)
        return held

    def _header_item(self, item: dict, bindings: dict) -> None:
        text, ref = None, None
        if item["kind"] == "text":
            content = item["content"]
            if "text" in content:
                text = content["text"]
            else:
                binding = bindings.get(item["id"], content["binding"])
                problems = headers.binding_problems(binding)
                if problems:
                    raise SpecError(config.data(*MESSAGES_PATH)["page"]["header_binding"].format(id=item["id"], problems=config.listed(problems)))
                if binding is None:
                    if not self.context.outline:
                        raise SpecError(f"header {item['id']!r} requires a report measure binding for {content['intent']!r}")
                    text = content["preview"]
                    note = f"header {item['id']!r} uses explicit sample content until its report measure is bound"
                    if note not in self.factory.notes:
                        self.factory.notes.append(note)
                else:
                    ref = self.factory.fields.ref(binding)
                    if ref.kind != "Measure":
                        raise SpecError(f"header {item['id']!r} must bind a measure, not a column")
        left, top, right, bottom = item["box"]
        if item["kind"] == "text":
            lines = 1 if text is None else text.count("\n") + 1
            top, bottom = text_metrics.line_room(top, bottom, item["style"]["fontSize"], lines, self.frame.height)
        self._place(layout.Box(left, top, right - left, bottom - top), headers.child(item, text, ref))
