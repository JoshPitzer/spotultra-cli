from pathlib import Path

from ..... import config
from .....core import pbip, settings, storage
from .....core.catalog import content as catalog_content
from .....core.catalog import records as catalog_records
from .....core.catalog import roots as catalog_roots
from .....core.catalog import templates as catalog_templates
from .....core.model import tmdl
from .....core.report import slots, writer
from .....errors import ProjectError, ServiceError
from .....service import fabric, powerbi
from ....shared import report_members, state
from ...example import texts as example_texts
from ..library import appearance, loading, references
from . import assembly, stored

MY_WORKSPACE = "My Workspace"


def preview(root: Path, reference: str | None, workspace: str | None, replace: bool, gallery: bool = False, component: str | None = None) -> dict:
    home = catalog_content.preview_dir(root.resolve())
    build = home / stored.WORK_DIR / stored.BUILD_DIR
    if build.resolve() != build:
        raise ProjectError(f"{build}: the preview build directory must stay inside the catalog without symbolic links")
    with catalog_templates.template_lock(root):
        folder = catalog_templates.locate_report_template(root, reference)
        record = catalog_records.template_record(folder)
        template = settings.report_template_in(folder)
        record["template_sha256"] = settings.template_digest(template)
    held = slots.read(template["layout"].get("slots"))
    for name in ("model.yaml", assembly.STAND_INS_FILE if held and not gallery else "report.yaml"):
        if not (home / name).is_file():
            raise ProjectError(f"{home / name} is missing: `spotultra catalog init` writes the template preview; nothing else does")
    model, bound = loading.load(root, template["visuals"], template["rules"]["slicers"]["modes"])
    library = assembly.template_library(template, bound)
    if gallery:
        library["layout"].pop("slots", None)
        spec = assembly.gallery(model, bound, library, component)
    elif held:
        spec = assembly.composed(assembly.stand_ins(home / assembly.STAND_INS_FILE), held, bound, library["rules"], library["visuals"])
        visual_slots = [slot for slot in library["layout"]["slots"] if slot["role"] == "visual"]
        for slot, definition in zip(visual_slots, spec["pages"][0]["visuals"], strict=True):
            slot["visual"] = appearance.normalized_style(bound, slot.get("visual") or {}, definition, library["visuals"])
        slicer_slots = [slot for slot in library["layout"]["slots"] if slot["role"] == "slicer"]
        for slot, definition in zip(slicer_slots, spec["pages"][0]["slicers"], strict=True):
            style = assembly.slicer_style(slot.get("slicer") or {}, library["rules"])
            slot["slicer"] = appearance.normalized_slicer(bound, style, definition, bound.modes)
    else:
        spec = references.report(writer.load(home / "report.yaml"), bound)
    with storage.lock(home / stored.WORK_DIR / "deploy.lock"):
        return _deploy_preview(home, record, spec, model, library, workspace, replace)


def _deploy_preview(home: Path, record: dict, spec: dict, model, library: dict, workspace: str | None, replace: bool) -> dict:
    known = stored.read(home)
    workspace_id = fabric.workspace_id(workspace or known.get("workspace_id") or MY_WORKSPACE)
    if known.get("workspace_id") != workspace_id:
        known = {"workspace_id": workspace_id}
    build = home / stored.WORK_DIR / stored.BUILD_DIR
    model_folder = tmdl.write(model, build)
    parts = pbip.parts(model_folder)
    digest = pbip.digest(parts)
    existing = fabric.find(workspace_id, "SemanticModel", model.name)
    _refuse_foreign(existing, known.get("model_id"), "SemanticModel", model.name, replace)
    owned = existing is not None and existing == known.get("model_id")
    deployed = {"name": model.name, "id": existing}
    if owned and known.get("model_sha256") == digest:
        deployed["unchanged"] = True
    else:
        if not owned or known.get("model_pending_sha256") != digest:
            known.pop("model_sha256", None)
            known.pop("model_pending_sha256", None)
            if owned:
                stored.write(home, known)
            item = fabric.deploy(workspace_id, "SemanticModel", model.name, parts, existing)
            deployed["id"] = item["id"]
            known.update(model_id=item["id"], model_pending_sha256=digest, model_deployed_at=state.now())
            stored.write(home, known)
        refresh = powerbi.refresh(workspace_id, deployed["id"])
        if refresh.get("status") != "Completed":
            raise ServiceError(f"the preview model did not refresh ({refresh.get('status')}): {refresh.get('error') or 'no detail'}")
        deployed["refreshed"] = True
        known["model_sha256"] = known.pop("model_pending_sha256")
        stored.write(home, known)
    data_source = f"{config.get('cloud', 'powerbi_xmla')}/{fabric.workspace_name(workspace_id)}"
    members = report_members.resolve(spec, model, library, lambda query: powerbi.execute_dax(workspace_id, deployed["id"], query))
    built = writer.write(spec, model, build, library, data_source, deployed["id"], outline=True, palette_members=members)
    report_parts = pbip.bind_for_service(pbip.parts(built["folder"]), deployed["id"])
    report_name = pbip.identify(built["folder"])[1]
    existing_report = fabric.find(workspace_id, "Report", report_name)
    _refuse_foreign(existing_report, known.get("report_id"), "Report", report_name, replace)
    report = fabric.deploy(workspace_id, "Report", report_name, report_parts, existing_report)
    known.update(
        report_id=report["id"],
        report_template=record["report_template"],
        report_deployed_at=state.now(),
        report_build={
            "folder": built["folder"].name,
            "sha256": pbip.digest(report_parts),
            "template_sha256": record["template_sha256"],
            "slot_visuals": built["slot_visuals"],
        },
    )
    stored.write(home, known)
    return {
        "report_template": record["report_template"],
        "name": record["name"],
        "tenant_id": config.get("tenant", "id"),
        "workspace_id": workspace_id,
        "model": deployed,
        "report": {"name": report_name, "id": report["id"], "pages": built["pages"], "visuals": built["visuals"]},
        "warnings": built["warnings"],
        "url": powerbi.report_url(workspace_id, report["id"]),
        "next": example_texts.next_step(
            "preview_from_image" if library["layout"].get("slots") else "preview_from_template",
            template=record["report_template"],
            source="" if record.get("example_source") else " --example <reviewed-example-id>",
        ),
    }


def _refuse_foreign(existing: str | None, known_id: str | None, item_type: str, name: str, replace: bool) -> None:
    if existing and existing != known_id and not replace:
        raise ProjectError(
            f"{item_type} '{name}' already exists in the workspace (id {existing}) and was not deployed by the template preview; pass --replace to overwrite it"
        )


def catalog_preview(component: str | None = None, workspace: str | None = None) -> dict:
    root = catalog_roots.resolve(None, Path.cwd())
    return preview(root, None, workspace, False, gallery=True, component=component)
