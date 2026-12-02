import hashlib
import json
from collections import Counter
from pathlib import Path

from .... import config, datafiles, textfiles
from ....core import pbip, settings, storage
from ....core.catalog import content as catalog_content
from ....core.catalog import examples as catalog_examples
from ....core.catalog import records as catalog_records
from ....core.catalog import templates as catalog_templates
from ....core.design import constants
from ....core.design.framing import loading as framing_loading
from ....errors import ProjectError
from ..example import layout as example_layout
from ..example import staging, transaction
from .preview import stored


def _pbir() -> dict:
    return config.data(*datafiles.FORMATS_PBIR)


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["templates"]["comparison_context"]


def _names() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)


def _records() -> dict:
    return config.data(*datafiles.EXAMPLE_RECORDS)


def _rect(position: dict) -> list:
    return [position["x"], position["y"], position["x"] + position["width"], position["y"] + position["height"]]


def _review(root: Path, origin: dict | None, source: str | None):
    exchange, messages = _names(), _messages()
    manifest, recorded = exchange["example_manifest"], exchange["example_source"]
    identity = source or (origin or {}).get(recorded["example"])
    if not identity:
        raise ProjectError(messages["no_source"])
    entry = staging.entry(root, identity)
    example = entry[manifest["example"]]
    if origin and example != origin[recorded["example"]]:
        raise ProjectError(messages["other_source"].format(example=origin[recorded["example"]]))
    stage = catalog_examples.example_stage(root, example)
    with staging.lock(root, example):
        record = staging.manifest(stage)
        if transaction.pending(stage) or not record.get(staging.REVIEWED):
            raise ProjectError(messages["not_reviewed"].format(example=example))
        digest = hashlib.sha256((stage / staging.STAGE_FILE).read_bytes()).hexdigest()
        raw = catalog_examples.example_raw(root, entry)
        if raw.resolve() != raw or hashlib.sha256(raw.read_bytes()).hexdigest() != entry[manifest["sha256"]]:
            raise ProjectError(messages["raw_changed"])
        if origin and (origin.get(recorded["stage_sha256"]) != digest or origin.get(recorded["raw_sha256"]) != entry[manifest["sha256"]]):
            raise ProjectError(messages["stage_changed"])
        image = framing_loading.load(raw)
        records = _records()
        left, top, right, bottom = record[records["stage"]["targets"]][constants.CANVAS_TARGET][records["target"]["box"]]
        if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
            raise ProjectError(messages["canvas_outside"])
        return entry, record, digest, image.crop((left, top, right, bottom))


def _source_components(record: dict) -> dict:
    records = _records()
    keys, group_keys, element, node = records["target"], records["element_group"], records["element"], records["design_node"]
    navigation, nav_item = records["navigation_design"], records["navigation_item"]
    component = _names()["template_comparison"]["component"]
    result = {}
    for name, target in staging.targets().items():
        layer = record[records["stage"]["targets"]][name]
        if not target.get("slot") or layer[keys["status"]] != staging.CAPTURED:
            continue
        design = layer.get(keys["design"], {})
        choices = {tuple(item[node["box"]]): item for item in design} if isinstance(design, list) else {}
        names = {tuple(box): role for role, box in layer.get(keys["names"], {}).items() if box}
        for group in layer[keys["elements"]]:
            for item in group[group_keys["items"]]:
                box = tuple(item[element["box"]])
                role = names.get(box, target["slot"])
                placed = box
                chosen = choices.get(box, design if isinstance(design, dict) else {})
                if box in names:
                    rooms = record[records["stage"]["text_layout"]][records["text_layout"]["rooms"]]
                    placed = example_layout.placed(rooms[name][role], example_layout.alignment(layer, role))
                    chosen = {node["box"]: list(box), node["typography"]: layer.get(keys["typography"], {}).get(role, {})}
                if role == records["designs"]["navigation"] and isinstance(design, dict):
                    nav = next((part for part in design.get(navigation["items"], []) if tuple(part.get(nav_item["element"], [])) == box), None)
                    if nav:
                        placed = tuple(nav[nav_item["box"]])
                        chosen = {**nav, **{key: design[key] for key in (navigation["states"], navigation["surface"]) if key in design}}
                result[role, placed] = {
                    component["layer"]: target["layer"],
                    component["source_box"]: list(box),
                    component["region"]: group[group_keys["region"]],
                    component["parts"]: item.get(element["parts"], []),
                    component["design"]: chosen,
                }
    return result


def _json(path: Path) -> dict:
    try:
        data = json.loads(textfiles.read(path))
    except (OSError, ValueError) as exc:
        raise ProjectError(_messages()["unreadable"].format(path=path, error=exc)) from None
    if not isinstance(data, dict):
        raise ProjectError(_messages()["not_object"].format(path=path))
    return data


def _built_page(root: Path, template_id: str, template_sha: str, page: str | None):
    messages, names, pbir = _messages(), _names(), _pbir()
    saved, files, comparison = names["preview_state"], pbir["files"], names["template_comparison"]
    home = catalog_content.preview_dir(root)
    build = home / stored.WORK_DIR / stored.BUILD_DIR
    if build.resolve() != build:
        raise ProjectError(messages["build_outside"])
    with storage.lock(home / stored.WORK_DIR / names["template_preview"]["deploy_lock"]):
        known = stored.read(home)
        if not known.get(saved["report_id"]) or known.get(saved["report_template"]) != template_id:
            raise ProjectError(messages["not_deployed"].format(template=template_id))
        receipt, folder = _built_folder(build, known, saved, files, messages, template_id, template_sha)
        digest = pbip.digest(pbip.bind_for_service(pbip.parts(folder), known[names["records"]["model_id"]]))
        if receipt and receipt.get(saved["sha256"]) != digest:
            raise ProjectError(messages["build_changed"])
        selected, pages, page_keys = _page_of(folder, pbir, files, messages, page)
        native = _native_visuals(comparison, pbir, pages, files, selected, page_keys, names)
        mapping = receipt[saved["slot_visuals"]].get(selected[page_keys["name"]]) if receipt else None
        if receipt and not mapping:
            raise ProjectError(messages["page_unslotted"])
        provenance = {key: known[key] for key in (names["records"]["workspace_id"], saved["report_id"], saved["report_deployed_at"]) if key in known}
        checks, recorded = comparison["verification"], comparison["provenance"]
        return (
            selected,
            native,
            mapping,
            {**provenance, recorded["build_sha256"]: digest, recorded["deployment"]: checks["verified"] if receipt else checks["unverified"]},
        )


def _built_folder(build, known, saved, files, messages, template_id, template_sha) -> tuple:
    receipt = known.get(saved["report_build"])
    if receipt is not None:
        if not isinstance(receipt, dict) or not isinstance(receipt.get(saved["slot_visuals"]), dict):
            raise ProjectError(messages["receipt_incomplete"])
        if receipt.get(saved["template_sha256"]) != template_sha:
            raise ProjectError(messages["template_changed"].format(template=template_id))
        folder = storage.child_path(build, receipt.get(saved["folder"]))
    else:
        reports = sorted(build.glob(f"*{files['report_suffix']}"))
        if len(reports) != 1:
            raise ProjectError(messages["build_unknown"])
        folder = reports[0]
    if not folder.is_dir() or folder.resolve() != folder or any(p.is_symlink() for p in folder.rglob("*")):
        raise ProjectError(messages["build_unusable"])
    return receipt, folder


def _page_of(folder, pbir, files, messages, page) -> tuple:
    page_keys, order = pbir["page"], pbir["pages"]
    pages = folder / files["definition_folder"] / files["pages_folder"]
    metadata = _json(pages / files["pages"])
    available = [_json(storage.child_path(pages, key) / files["page"]) for key in metadata[order["page_order"]]]
    which = page or metadata[order["active_page_name"]]
    hits = [p for p in available if which in (p[page_keys["name"]], p[page_keys["display_name"]])]
    if len(hits) != 1:
        raise ProjectError(messages["page"].format(pages=config.listed(str((p[page_keys["display_name"]], p[page_keys["name"]])) for p in available)))
    selected = hits[0]
    return selected, pages, page_keys


def _native_visuals(comparison, pbir, pages, files, selected, page_keys, names) -> list:
    native, own, visual_keys = [], comparison["native"], pbir["visual_config"]
    visuals_dir = storage.child_path(pages, selected[page_keys["name"]]) / files["visuals_folder"]
    for path in sorted(visuals_dir.glob(f"*/{files['visual']}")):
        data = _json(path)
        visual = data.get(pbir["visual"]["visual"], {})
        native.append(
            {
                names["result"]["name"]: data[pbir["visual"]["name"]],
                own["type"]: visual.get(visual_keys["visual_type"]),
                own["box"]: _rect(data[pbir["visual"]["position"]]),
                own["objects"]: visual.get(visual_keys["objects"], {}),
                own["container"]: visual.get(visual_keys["container_objects"], {}),
                own["query_roles"]: list(visual.get(visual_keys["query"], {}).get(pbir["visual_query"]["query_state"], {})),
            }
        )
    return native


def _components(layout: dict, record: dict, native: list, mapping: dict | None) -> tuple[list, list]:
    names = _names()
    comparison, identity_key, name_key = names["template_comparison"], names["result"]["id"], names["result"]["name"]
    component, native_box, mappings = comparison["component"], comparison["native"]["box"], comparison["mappings"]
    source = _source_components(record)
    result, ordinals = [], Counter()
    by_name = {item[name_key]: item for item in native}
    for slot in layout.get("slots", []):
        role = slot["role"]
        box = _rect(slot)
        ordinals[role] += 1
        identity = f"{role}:{ordinals[role]}"
        detail = source.pop((role, tuple(box)), None)
        if mapping is not None:
            emitted = [by_name[key] for key in mapping.get(identity, []) if key in by_name]
            status = mappings["exact"] if emitted and detail else mappings["unmapped"]
        else:
            boxes = [box, *[item["box"] for item in slot.get(role, {}).get("items", []) if "box" in item]]
            emitted = [item for item in native if item[native_box] in boxes]
            status = mappings["geometry_only"] if emitted and detail else mappings["unmapped"]
        missing = {component["layer"]: None, component["source_box"]: None, component["region"]: None, component["design"]: {}, component["parts"]: []}
        result.append(
            {
                identity_key: identity,
                component["role"]: role,
                component["box"]: box,
                **(detail or missing),
                component["slot"]: slot,
                component["emitted"]: emitted,
                component["mapping"]: status,
            }
        )
    return result, [{component["role"]: role, component["box"]: list(box), **detail} for (role, box), detail in source.items()]


def load(root: Path, reference: str | None, source: str | None = None, page: str | None = None) -> dict:
    root = root.resolve()
    with catalog_templates.template_lock(root):
        folder = catalog_templates.locate_report_template(root, reference)
        record = catalog_records.template_record(folder)
        template = catalog_content.read_report_template(folder, authoring=False)
        template_sha = settings.template_digest(template)
    messages, names = _messages(), _names()
    if not template["layout"].get("slots"):
        raise ProjectError(messages["no_slots"])
    origin = record.get(names["template_record"]["example_source"])
    entry, stage, stage_sha, canvas = _review(root, origin, source)
    selected, native, mapping, provenance = _built_page(root, folder.name, template_sha, page)
    if [selected["width"], selected["height"]] != list(canvas.size):
        raise ProjectError(messages["canvas_differs"])
    components, unmatched = _components(template["layout"], stage, native, mapping)
    comparison, result = names["template_comparison"], names["result"]
    own, emitted_key, mapping_key = comparison["record"], comparison["component"]["emitted"], comparison["component"]["mapping"]
    matched = {item[result["name"]] for component in components for item in component[emitted_key]}
    unmatched_emitted = [item for item in native if item[result["name"]] not in matched]
    warnings = []
    if unmatched or unmatched_emitted or any(c[mapping_key] == comparison["mappings"]["unmapped"] for c in components):
        warnings.append(messages["unmatched"])
    if origin is None:
        warnings.append(messages["supplied_source"])
    if mapping is None:
        warnings.append(messages["no_receipts"])
    manifest, recorded, checks, page_keys = names["example_manifest"], names["example_source"], comparison["verification"], _pbir()["page"]
    return {
        names["template_result"]["example"]: entry[manifest["example"]],
        result["report_template"]: folder.name,
        result["name"]: record[names["template_record"]["name"]],
        "source_canvas": canvas,
        own["size"]: list(canvas.size),
        own["page"]: selected[page_keys["display_name"]],
        own["page_id"]: selected[page_keys["name"]],
        own["provenance"]: {
            **provenance,
            comparison["provenance"]["stage"]: checks["verified"] if origin is not None else checks["unverified"],
            recorded["raw_sha256"]: entry[manifest["sha256"]],
            recorded["stage_sha256"]: stage_sha,
            names["preview_state"]["template_sha256"]: template_sha,
        },
        own["components"]: components,
        own["unmatched_source"]: unmatched,
        own["unmatched_emitted"]: unmatched_emitted,
        result["warnings"]: warnings,
    }
