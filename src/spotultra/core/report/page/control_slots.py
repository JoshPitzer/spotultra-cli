from .... import config, datafiles
from .. import controls, headers, layout, navigation, pbir, slots
from .base import Base


class ControlSlots(Base):
    def _controls(self, found: list[slots.Slot]) -> list[slots.Slot]:
        given, texts, kinds = self._keys(), self._texts(), config.data(*datafiles.REPORT_CONTROLS)["item_kinds"]
        held = slots.of(found, self._slots()["roles"]["control"])
        key = given["controls"]
        bindings = self.spec.get(key, {})
        if not isinstance(bindings, dict):
            self.errors.add(self.spec, key, texts["controls_mapping"])
            return held
        known = {item["id"] for slot in held for item in slot.control.get("items", []) if item.get("kind") == kinds["button"]}
        for identity, binding in bindings.items():
            if identity not in known:
                self.errors.add(self.spec, key, texts["control_unknown"].format(identity=identity))
            for problem in controls.binding_problems(binding):
                self.errors.add(bindings, identity, texts["control_problem"].format(identity=identity, problem=problem))
        for ordinal, slot in enumerate(held, 1):
            placed = len(self.containers)
            if not slot.control:
                self.errors.add(self.spec, key, texts["control_definition"])
                continue
            for item in slot.control["items"]:
                binding = bindings.get(item["id"], item["binding"])
                if item["kind"] == kinds["text"]:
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
        given, texts = self._keys(), self._texts()
        if binding is None:
            if self.context.outline:
                self.factory.notes.append(texts["control_reference"].format(identity=identity))
            else:
                self.errors.add(self.spec, given["controls"], texts["control_unbound"].format(identity=identity))
            return None
        vocab, types = pbir.names(), config.data(*datafiles.REPORT_CONTROLS)["binding_types"]
        props, links = vocab["properties"], vocab["link_types"]
        kind = binding[given["binding_type"]]
        native = {types["clear_slicers"]: links["clear_all_slicers"], types["apply_slicers"]: links["apply_all_slicers"], types["back"]: links["back"]}
        if kind in native:
            return {props["type"]: pbir.literal(native[kind])}
        target = binding[given["binding_target"]]
        if kind == types["page"]:
            if target not in self.context.ids:
                if self.context.outline:
                    self.factory.notes.append(texts["control_page_absent"].format(identity=identity, target=target))
                else:
                    self.errors.add(self.spec, given["controls"], texts["control_page_unknown"].format(identity=identity, target=target))
                return None
            return {props["type"]: pbir.literal(links["page_navigation"]), props["navigation_section"]: pbir.literal(self.context.ids[target])}
        if kind == types["url"]:
            return {props["type"]: pbir.literal(links["web_url"]), props["web_url"]: pbir.literal(target)}
        if self.context.outline and target not in {bookmark[vocab["bookmark"]["name"]] for bookmark in self.context.bookmarks}:
            self.factory.notes.append(texts["control_bookmark_absent"].format(identity=identity, target=target))
            return None
        self.context.control_bookmarks.append((identity, target))
        return {props["type"]: pbir.literal(links["bookmark"]), props["bookmark"]: pbir.literal(target)}

    def _navigation_fillers(self, held):
        if not held:
            return []
        pages = [page for page, target in self.context.ids.items() if target in self.context.shown]
        individual = len(held) > 1 or bool(held[0].navigation)
        texts = self._texts()
        if individual and len(held) < len(pages):
            missing = ", ".join(repr(page) for page in pages[len(held) :])
            problem = texts["navigation_capacity"].format(held=len(held), count=len(pages), missing=missing)
            self.errors.add(self.report, self._keys()["pages"], problem)
            return []
        label = "fixed_navigation_checked" if individual else "native_navigation_used"
        self.context.navigation_check = texts[label].format(count=len(pages), pages=", ".join(repr(page) for page in pages))
        if individual:
            return [lambda box, slot=slot, page=page: self._checked_navigation_item(slot, page) for slot, page in zip(held, pages, strict=False)]
        return [lambda box: self._place(self.factory.navigation_room(box, len(pages)), self.factory.navigation(box))]

    def _checked_navigation_item(self, slot: slots.Slot, page: str) -> None:
        self._navigation_item(slot, page)
        vocab = pbir.names()
        visual = self.containers[-1][vocab["visual"]["visual"]]
        objects, props = vocab["objects"], vocab["properties"]
        controls = vocab["visual_config"]
        links = visual.get(controls["container_objects"], {}).get(objects["visual_link"], [])
        bindings = [entry.get(objects["properties"], {}) for entry in links]
        target = pbir.literal(self.context.ids[page])
        kind = pbir.literal(vocab["link_types"]["page_navigation"])
        action = visual.get(controls["visual_type"]) == vocab["visual_types"]["action_button"]
        enabled = [link for link in bindings if link.get(props["show"]) == pbir.literal(True)]
        if not action or not any(link.get(props["type"]) == kind and link.get(props["navigation_section"]) == target for link in enabled):
            self.errors.add(self.spec, self._keys()["page_name"], self._texts()["navigation_target"].format(page=page))

    def _navigation_item(self, slot: slots.Slot, page: str) -> None:
        if not slot.navigation:
            self._place(slot.box, self._page_button(page))
            return
        active = page == self.spec[self._keys()["page_name"]]
        asset = slot.navigation.get("selected_asset")
        if active and asset:
            self._place(slot.box, headers.stretched_image(asset))
        props, links = pbir.names()["properties"], pbir.names()["link_types"]
        link = {
            props["type"]: pbir.literal(links["page_navigation"]),
            props["navigation_section"]: pbir.literal(self.context.ids[page]),
            props["tooltip"]: pbir.literal(page),
        }
        item, note = navigation.button(slot.navigation, slot.box, page, active, self.theme.fit)
        if note and note not in self.factory.notes:
            self.factory.notes.append(note)
        self._place(slot.box, self.factory.control(item, link))

    def _page_button(self, page: str) -> dict:
        props, links = pbir.names()["properties"], pbir.names()["link_types"]
        link = {props["type"]: pbir.literal(links["page_navigation"]), props["navigation_section"]: pbir.literal(self.context.ids[page])}
        return self.factory.page_button(page, link, page, page == self.spec[self._keys()["page_name"]])
