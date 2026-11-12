from .. import controls, headers, layout, navigation, pbir, slots
from .base import Base


class ControlSlots(Base):
    def _controls(self, found: list[slots.Slot]) -> list[slots.Slot]:
        held = slots.of(found, "control")
        bindings = self.spec.get("controls", {})
        if not isinstance(bindings, dict):
            self.errors.add(self.spec, "controls", "controls must map interpreted control ids to action bindings")
            return held
        known = {item["id"] for slot in held for item in slot.control.get("items", []) if item.get("kind") == "button"}
        for identity, binding in bindings.items():
            if identity not in known:
                self.errors.add(self.spec, "controls", f"control binding {identity!r} does not name a button in the template")
            for problem in controls.binding_problems(binding):
                self.errors.add(bindings, identity, f"control {identity!r}: {problem}")
        for ordinal, slot in enumerate(held, 1):
            placed = len(self.containers)
            if not slot.control:
                self.errors.add(
                    self.spec, "controls", "a control slot requires its interpreted staged definition; refine the controls stage and regenerate the template"
                )
                continue
            for item in slot.control["items"]:
                binding = bindings.get(item["id"], item["binding"])
                if item["kind"] == "text":
                    link = None
                elif controls.binding_problems(binding):
                    continue
                else:
                    link = self._control_link(item["id"], binding)
                left, top, right, bottom = item["box"]
                self._place(layout.Box(left, top, right - left, bottom - top), self.factory.control(item, link))
            self._slot_visuals(slot.role, ordinal, placed)
        return held

    def _control_link(self, identity: str, binding: dict | None) -> dict | None:
        if binding is None:
            if self.context.outline:
                self.factory.notes.append(f"control {identity!r} is shown as a visual reference until its report action is bound")
            else:
                self.errors.add(self.spec, "controls", f"control {identity!r} requires a report action binding")
            return None
        kind = binding["type"]
        native = {"clear_slicers": "ClearAllSlicers", "apply_slicers": "ApplyAllSlicers", "back": "Back"}
        if kind in native:
            return {"type": pbir.literal(native[kind])}
        target = binding["target"]
        if kind == "page":
            if target not in self.context.ids:
                if self.context.outline:
                    self.factory.notes.append(f"control {identity!r} references page {target!r}, which is absent from the preview")
                else:
                    self.errors.add(self.spec, "controls", f"control {identity!r} targets unknown page {target!r}")
                return None
            return {"type": pbir.literal("PageNavigation"), "navigationSection": pbir.literal(self.context.ids[target])}
        if kind == "url":
            return {"type": pbir.literal("WebUrl"), "webUrl": pbir.literal(target)}
        if self.context.outline and target not in {bookmark["name"] for bookmark in self.context.bookmarks}:
            self.factory.notes.append(f"control {identity!r} references bookmark {target!r}, which is absent from the preview")
            return None
        self.context.control_bookmarks.append((identity, target))
        return {"type": pbir.literal("Bookmark"), "bookmark": pbir.literal(target)}

    def _navigation_item(self, slot: slots.Slot, page: str) -> None:
        if not slot.navigation:
            self._place(slot.box, self._page_button(page))
            return
        active = page == self.spec["name"]
        asset = slot.navigation.get("selected_asset")
        if active and asset:
            self._place(slot.box, headers.stretched_image(asset))
        link = {"type": pbir.literal("PageNavigation"), "navigationSection": pbir.literal(self.context.ids[page]), "tooltip": pbir.literal(page)}
        item, note = navigation.button(slot.navigation, slot.box, page, active, self.theme.fit)
        if note and note not in self.factory.notes:
            self.factory.notes.append(note)
        self._place(slot.box, self.factory.control(item, link))

    def _page_button(self, page: str) -> dict:
        link = {"type": pbir.literal("PageNavigation"), "navigationSection": pbir.literal(self.context.ids[page])}
        return self.factory.page_button(page, link, page, page == self.spec["name"])
