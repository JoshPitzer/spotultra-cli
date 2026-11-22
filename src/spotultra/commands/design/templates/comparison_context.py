import hashlib
import json
from collections import Counter
from pathlib import Path

from .... import config
from ....core import pbip, settings, storage
from ....core.catalog import content as catalog_content
from ....core.catalog import examples as catalog_examples
from ....core.catalog import records as catalog_records
from ....core.catalog import templates as catalog_templates
from ....core.design.framing import loading as framing_loading
from ....errors import ProjectError
from ..example import layout as example_layout
from ..example import staging, transaction
from .preview import stored

MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
FORMATS_DIR = "formats"
PBIR_FILE = "pbir.yaml"
LAYOUT_PATH = ("exchange", "layout.yaml")


def _pbir_page() -> dict:
    return config.data(FORMATS_DIR, PBIR_FILE)["page"]


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["comparison_context"]


def _rect(position: dict) -> list:
    return [position["x"], position["y"], position["x"] + position["width"], position["y"] + position["height"]]


def _review(root: Path, origin: dict | None, source: str | None):
    exchange = config.data(*LAYOUT_PATH)
    manifest, recorded = exchange["example_manifest"], exchange["example_source"]
    identity = source or (origin or {}).get(recorded["example"])
    if not identity:
        raise ProjectError("this template has no recorded source example; use --example <id> to compare an existing reviewed example")
    entry = staging.entry(root, identity)
    example = entry[manifest["example"]]
    if origin and example != origin[recorded["example"]]:
        raise ProjectError(f"the template was promoted from example {origin[recorded['example']]}; choose its recorded source")
    stage = catalog_examples.example_stage(root, example)
    with staging.lock(root, example):
        record = staging.manifest(stage)
        if transaction.pending(stage) or not record.get(staging.REVIEWED):
            raise ProjectError(f"example {example} needs a completed stage and review")
        digest = hashlib.sha256((stage / staging.STAGE_FILE).read_bytes()).hexdigest()
        raw = catalog_examples.example_raw(root, entry)
        if raw.resolve() != raw or hashlib.sha256(raw.read_bytes()).hexdigest() != entry[manifest["sha256"]]:
            raise ProjectError("the source image no longer matches the catalog intake")
        if origin and (origin.get(recorded["stage_sha256"]) != digest or origin.get(recorded["raw_sha256"]) != entry[manifest["sha256"]]):
            raise ProjectError("the reviewed stage differs from the promoted version; promote the reviewed example and deploy its preview again")
        image = framing_loading.load(raw)
        left, top, right, bottom = record["targets"]["canvas-content"]["box"]
        if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
            raise ProjectError("the reviewed canvas is outside the source image")
        return entry, record, digest, image.crop((left, top, right, bottom))


def _source_components(record: dict) -> dict:
    result = {}
    for name, target in staging.targets().items():
        layer = record["targets"][name]
        if not target.get("slot") or layer["status"] != staging.CAPTURED:
            continue
        design = layer.get("design", {})
        choices = {tuple(item["box"]): item for item in design} if isinstance(design, list) else {}
        names = {tuple(box): role for role, box in layer.get("names", {}).items() if box}
        for group in layer["elements"]:
            for item in group["items"]:
                box = tuple(item["box"])
                role = names.get(box, target["slot"])
                placed = box
                chosen = choices.get(box, design if isinstance(design, dict) else {})
                if box in names:
                    placed = example_layout.placed(record["text_layout"]["rooms"][name][role], example_layout.alignment(layer, role))
                    chosen = {"box": list(box), "typography": layer.get("typography", {}).get(role, {})}
                if role == "navigation" and isinstance(design, dict):
                    nav = next((part for part in design.get("items", []) if tuple(part.get("element", [])) == box), None)
                    if nav:
                        placed = tuple(nav["box"])
                        chosen = {**nav, **{key: design[key] for key in ("states", "surface") if key in design}}
                result[role, placed] = {
                    "layer": target["layer"],
                    "source_box": list(box),
                    "region": group["region"],
                    "parts": item.get("parts", []),
                    "design": chosen,
                }
    return result


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise ProjectError(f"cannot read preview evidence {path}: {exc}") from None
    if not isinstance(data, dict):
        raise ProjectError(f"{path}: expected a preview definition object")
    return data


def _built_page(root: Path, template_id: str, template_sha: str, page: str | None):
    home = catalog_content.preview_dir(root)
    build = home / stored.WORK_DIR / stored.BUILD_DIR
    if build.resolve() != build:
        raise ProjectError("the preview build must be inside the catalog")
    with storage.lock(home / stored.WORK_DIR / "deploy.lock"):
        known = stored.read(home)
        if not known.get("report_id") or known.get("report_template") != template_id:
            raise ProjectError(f"the current tenant has no current deployment of this template; run `spotultra report-template preview {template_id}`")
        receipt = known.get("report_build")
        if receipt is not None:
            if not isinstance(receipt, dict) or not isinstance(receipt.get("slot_visuals"), dict):
                raise ProjectError("the deployment receipt is incomplete; deploy the template preview again")
            if receipt.get("template_sha256") != template_sha:
                raise ProjectError(f"the template changed after deployment; run `spotultra report-template preview {template_id}` again")
            folder = storage.child_path(build, receipt.get("folder"))
        else:
            reports = sorted(build.glob("*.Report"))
            if len(reports) != 1:
                raise ProjectError("cannot identify the report build for this older deployment; deploy the template preview again")
            folder = reports[0]
        if not folder.is_dir() or folder.resolve() != folder or any(p.is_symlink() for p in folder.rglob("*")):
            raise ProjectError("cannot use the saved preview build; deploy the template preview again")
        digest = pbip.digest(pbip.bind_for_service(pbip.parts(folder), known["model_id"]))
        if receipt and receipt.get("sha256") != digest:
            raise ProjectError("the local preview build differs from the successful deployment; deploy the template preview again")
        pages = folder / "definition" / "pages"
        metadata = _json(pages / "pages.json")
        available = [_json(storage.child_path(pages, key) / "page.json") for key in metadata["pageOrder"]]
        which = page or metadata["activePageName"]
        hits = [p for p in available if which in (p["name"], p["displayName"])]
        if len(hits) != 1:
            page = _pbir_page()
            raise ProjectError(_messages()["page"].format(pages=config.listed(str((p[page["display_name"]], p[page["name"]])) for p in available)))
        selected = hits[0]
        native = []
        visuals_dir = storage.child_path(pages, selected["name"]) / "visuals"
        for path in sorted(visuals_dir.glob("*/visual.json")):
            data = _json(path)
            visual = data.get("visual", {})
            native.append(
                {
                    "name": data["name"],
                    "type": visual.get("visualType"),
                    "box": _rect(data["position"]),
                    "objects": visual.get("objects", {}),
                    "container": visual.get("visualContainerObjects", {}),
                    "query_roles": list(visual.get("query", {}).get("queryState", {})),
                }
            )
        mapping = receipt["slot_visuals"].get(selected["name"]) if receipt else None
        if receipt and not mapping:
            raise ProjectError("this preview page has no image-template slots; select a slotted page from the deployed template preview")
        provenance = {key: known[key] for key in ("workspace_id", "report_id", "report_deployed_at") if key in known}
        return selected, native, mapping, {**provenance, "build_sha256": digest, "deployment": "verified" if receipt else "unverified"}


def _components(layout: dict, record: dict, native: list, mapping: dict | None) -> tuple[list, list]:
    source = _source_components(record)
    result, ordinals = [], Counter()
    by_name = {item["name"]: item for item in native}
    for slot in layout.get("slots", []):
        role = slot["role"]
        box = _rect(slot)
        ordinals[role] += 1
        identity = f"{role}:{ordinals[role]}"
        detail = source.pop((role, tuple(box)), None)
        if mapping is not None:
            emitted = [by_name[key] for key in mapping.get(identity, []) if key in by_name]
            status = "exact" if emitted and detail else "unmapped"
        else:
            boxes = [box, *[item["box"] for item in slot.get(role, {}).get("items", []) if "box" in item]]
            emitted = [item for item in native if item["box"] in boxes]
            status = "geometry_only" if emitted and detail else "unmapped"
        result.append(
            {
                "id": identity,
                "role": role,
                "box": box,
                **(detail or {"layer": None, "source_box": None, "region": None, "design": {}, "parts": []}),
                "slot": slot,
                "emitted": emitted,
                "mapping": status,
            }
        )
    return result, [{"role": role, "box": list(box), **detail} for (role, box), detail in source.items()]


def load(root: Path, reference: str | None, source: str | None = None, page: str | None = None) -> dict:
    root = root.resolve()
    with catalog_templates.template_lock(root):
        folder = catalog_templates.locate_report_template(root, reference)
        record = catalog_records.template_record(folder)
        template = catalog_content.read_report_template(folder, authoring=False)
        template_sha = settings.template_digest(template)
    if not template["layout"].get("slots"):
        raise ProjectError("this report template has no image slots to compare")
    origin = record.get("example_source")
    entry, stage, stage_sha, canvas = _review(root, origin, source)
    selected, native, mapping, provenance = _built_page(root, folder.name, template_sha, page)
    if [selected["width"], selected["height"]] != list(canvas.size):
        raise ProjectError("source and preview page canvas dimensions differ; select the matching template and page")
    components, unmatched = _components(template["layout"], stage, native, mapping)
    matched = {item["name"] for component in components for item in component["emitted"]}
    unmatched_emitted = [item for item in native if item["name"] not in matched]
    warnings = []
    if unmatched or unmatched_emitted or any(c["mapping"] == "unmapped" for c in components):
        warnings.append(_messages()["unmatched"])
    if origin is None:
        warnings.append("The source association was supplied with --example. This template has no recorded promotion fingerprint.")
    if mapping is None:
        warnings.append("This deployment predates component receipts. Native visuals are matched only by geometry and the build is unverified.")
    manifest = config.data(*LAYOUT_PATH)["example_manifest"]
    return {
        "example": entry[manifest["example"]],
        "report_template": folder.name,
        "name": record["name"],
        "source_canvas": canvas,
        "size": list(canvas.size),
        "page": selected["displayName"],
        "page_id": selected["name"],
        "provenance": {
            **provenance,
            "stage": "verified" if origin is not None else "unverified",
            "raw_sha256": entry[manifest["sha256"]],
            "stage_sha256": stage_sha,
            "template_sha256": template_sha,
        },
        "components": components,
        "unmatched_source": unmatched,
        "unmatched_emitted": unmatched_emitted,
        "warnings": warnings,
    }
