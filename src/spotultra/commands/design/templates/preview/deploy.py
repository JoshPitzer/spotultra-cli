from pathlib import Path

from ..... import config, datafiles
from .....core import pbip, settings, storage
from .....core.catalog import content as catalog_content
from .....core.catalog import records as catalog_records
from .....core.catalog import roots as catalog_roots
from .....core.catalog import templates as catalog_templates
from .....core.model import tmdl
from .....core.project import REPORT_FILE, is_guid
from .....core.report import slots, writer
from .....errors import ProjectError, ServiceError
from .....exchange import instructions, layout, requests, runs
from ....shared import report_members, target
from ....shared.publish import refreshing, replacing
from ....shared.session import authorization, command_run
from ...example import texts as example_texts
from ..library import appearance, loading, references
from . import assembly, stored

MODEL_KEY, REPORT_KEY = stored.ITEM_KEYS


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["templates"]["preview"]


def preview(root: Path, reference: str | None, workspace: str | None, replace: list, gallery: bool = False, component: str | None = None, args=None) -> dict:
    replace = replacing.replacements(replace, stored.ITEM_KEYS)
    home = catalog_content.preview_dir(root.resolve())
    build = home / stored.WORK_DIR / stored.BUILD_DIR
    if build.resolve() != build:
        raise ProjectError(_messages()["build_escapes"].format(path=build))
    with catalog_templates.template_lock(root):
        folder = catalog_templates.locate_report_template(root, reference)
        record = catalog_records.template_record(folder)
        template = settings.report_template_in(folder)
        record[layout.names()["preview_state"]["template_sha256"]] = settings.template_digest(template)
    held = slots.read(template["layout"].get("slots"))
    for name in (loading.MODEL_FILE, assembly.STAND_INS_FILE if held and not gallery else REPORT_FILE):
        if not (home / name).is_file():
            raise ProjectError(_messages()["preview_missing"].format(path=home / name))
    model, bound = loading.load(root, template["visuals"], template["rules"]["slicers"]["modes"])
    library = assembly.template_library(template, bound)
    if gallery:
        library["layout"].pop("slots", None)
        spec = assembly.gallery(model, bound, library, component)
    elif held:
        roles = config.data(*datafiles.REPORT_SLOTS)["roles"]
        spec = assembly.composed(assembly.stand_ins(home / assembly.STAND_INS_FILE), held, bound, library["rules"], library["visuals"])
        visual_slots = [slot for slot in library["layout"]["slots"] if slot["role"] == roles["visual"]]
        for slot, definition in zip(visual_slots, spec["pages"][0][slots.PAGE_KEYS[roles["visual"]]], strict=True):
            slot["visual"] = appearance.normalized_style(bound, slot.get("visual") or {}, definition, library["visuals"])
        slicer_slots = [slot for slot in library["layout"]["slots"] if slot["role"] == roles["slicer"]]
        for slot, definition in zip(slicer_slots, spec["pages"][0][slots.PAGE_KEYS[roles["slicer"]]], strict=True):
            style = assembly.slicer_style(slot.get("slicer") or {}, library["rules"])
            slot["slicer"] = appearance.normalized_slicer(bound, style, definition, bound.modes)
    else:
        spec = references.report(writer.load(home / REPORT_FILE), bound)
    with storage.lock(home / stored.WORK_DIR / layout.names()["template_preview"]["deploy_lock"]):
        return _deploy_preview(home, record, spec, model, library, workspace, replace, args)


def _deploy_preview(home: Path, record: dict, spec: dict, model, library: dict, workspace: str | None, replace: dict, args) -> dict:
    names = layout.names()
    records, result, decision, saved = names["records"], names["result"], names["decision"], names["preview_state"]
    choices = decision["preview_choices"]
    known = stored.read(home)
    workspace_id = _workspace(workspace or known.get(records["workspace_id"]))
    if known.get(records["workspace_id"]) != workspace_id:
        known = {records["workspace_id"]: workspace_id, **{k: v for k, v in known.items() if k in _held()}}
    work = _work(home, args)
    keys = names["decisions"]
    build = home / stored.WORK_DIR / stored.BUILD_DIR
    model_folder = tmdl.write(model, build)
    parts = pbip.parts(model_folder)
    digest = pbip.digest(parts)
    choice = work.decide(keys["preview_model"], lambda: _model_choice(home, known, digest, replace))
    deployed = {result["name"]: model.name, result["id"]: choice.get(decision["item"])}
    _deploy_model(names, records, result, decision, saved, choices, choice, deployed, model_folder, parts, workspace_id, work, known, digest, home)
    built, report_name, report_id, made = _deploy_report(
        names, result, saved, keys, record, spec, model, library, build, deployed, workspace_id, work, known, replace, home
    )
    return _preview_result(names, records, result, record, workspace_id, deployed, report_name, report_id, built, made, library)


def _deploy_model(names, records, result, decision, saved, choices, choice, deployed, model_folder, parts, workspace_id, work, known, digest, home) -> None:
    if choice[decision["action"]] == choices["unchanged"]:
        deployed[result["unchanged"]] = True
    else:
        if choice[decision["action"]] == choices["deploy"]:
            ask = _deploy_ask(model_folder, parts, workspace_id, choice, MODEL_KEY)
            [made] = work.round([ask])
            deployed[result["id"]] = str(made.value("item_id"))

            def recorded() -> None:
                known.pop(saved["model_sha256"], None)
                known.update({records["model_id"]: deployed[result["id"]], saved["model_pending_sha256"]: digest, saved["model_deployed_at"]: config.now()})
                stored.write(home, known)

            work.apply(made, recorded)
        found = target.ModelTarget(workspace_id, deployed[result["id"]], MODEL_KEY)
        [refreshed] = work.round([refreshing.refresh_ask(found)])
        refresh = refreshing.refreshed(refreshed)
        if refresh.get(target.member("refresh_status")) != target.member("refresh_completed"):
            raise ServiceError(
                instructions.text(
                    "preview_refresh",
                    status=refresh.get(target.member("refresh_status")),
                    error=refresh.get(target.member("refresh_error")) or instructions.text("no_detail"),
                )
            )
        deployed[names["template_result"]["refreshed"]] = True

        def settled() -> None:
            known[saved["model_sha256"]] = known.pop(saved["model_pending_sha256"], digest)
            stored.write(home, known)

        work.apply(refreshed, settled)


def _deploy_report(names, result, saved, keys, record, spec, model, library, build, deployed, workspace_id, work, known, replace, home) -> tuple:
    found = target.ModelTarget(workspace_id, deployed[result["id"]], MODEL_KEY)
    wanted = report_members.queries(spec, model, library)
    queries = requests.Queries().folders("palette")
    files = [(key, queries.add("palette", query, key)[0]) for key, query in wanted]
    asks = [target.workspace_ask(workspace_id)] + ([runs.Ask("queries", found.arguments(), request=queries.request(), own=MODEL_KEY)] if files else [])
    answers = work.round(asks)
    members = report_members.values({key: answers[1].rows(file) for key, file in files}) if files else {}
    data_source = names["xmla_source"].format(endpoint=config.get("cloud", "powerbi_xmla"), workspace=target.workspace_name(answers[0]))
    built = writer.write(spec, model, build, library, data_source, deployed[result["id"]], outline=True, palette_members=members)
    report_parts = pbip.bind_for_service(pbip.parts(built[result["folder"]]), deployed[result["id"]])
    report_name = pbip.identify(built[result["folder"]])[1]
    report_choice = work.decide(keys["preview_report"], lambda: _report_choice(known, replace))
    [made] = work.round([_deploy_ask(built[result["folder"]], report_parts, workspace_id, report_choice, REPORT_KEY)])
    report_id = str(made.value("item_id"))

    def placed() -> None:
        known.update(
            {
                saved["report_id"]: report_id,
                saved["report_template"]: record[names["template_record"]["report_template"]],
                saved["report_deployed_at"]: config.now(),
                saved["report_build"]: {
                    saved["folder"]: built[result["folder"]].name,
                    saved["sha256"]: pbip.digest(report_parts),
                    saved["template_sha256"]: record[saved["template_sha256"]],
                    saved["slot_visuals"]: built[result["slot_visuals"]],
                },
            }
        )
        stored.write(home, known)

    work.apply(made, placed)
    return built, report_name, report_id, made


def _preview_result(names, records, result, record, workspace_id, deployed, report_name, report_id, built, made, library) -> dict:
    template_record = names["template_record"]
    return {
        result["report_template"]: record[template_record["report_template"]],
        result["name"]: record[template_record["name"]],
        result["tenant_id"]: catalog_roots.tenant(),
        records["workspace_id"]: workspace_id,
        result["model"]: deployed,
        result["report"]: {
            result["name"]: report_name,
            result["id"]: report_id,
            result["pages"]: built[result["pages"]],
            result["visuals"]: built[result["visuals"]],
        },
        result["warnings"]: built[result["warnings"]],
        result["url"]: made.value("url"),
        result["next"]: example_texts.next_step(
            "preview_from_image" if library["layout"].get("slots") else "preview_from_template",
            template=record[template_record["report_template"]],
            source="" if record.get(template_record["example_source"]) else " --example <reviewed-example-id>",
        ),
    }


def _held() -> tuple[str, ...]:
    keys = layout.names()["project_record"]
    return keys["authorized_utc"], keys["authorized_workspace"]


def _workspace(given: str | None) -> str:
    if not given:
        raise ProjectError(instructions.text("guid_missing", what=layout.texts()["guid_things"]["workspace"], option=instructions.option("workspace")))
    if not is_guid(str(given)):
        raise ProjectError(
            instructions.text(
                "not_guid",
                where=instructions.option("workspace"),
                key=instructions.option("workspace"),
                value=given,
                what=layout.texts()["guid_things"]["workspace"],
            )
        )
    return str(given)


def _model_choice(home: Path, known: dict, digest: str, replace: dict) -> dict:
    names = layout.names()
    saved = names["preview_state"]
    choice = _chosen(known, digest, replace)
    if choice[names["decision"]["action"]] == names["decision"]["preview_choices"]["deploy"] and known.get(names["records"]["model_id"]):
        known.pop(saved["model_sha256"], None)
        known.pop(saved["model_pending_sha256"], None)
        stored.write(home, known)
    return choice


def _chosen(known: dict, digest: str, replace: dict) -> dict:
    names = layout.names()
    decision, saved = names["decision"], names["preview_state"]
    choices = decision["preview_choices"]
    if replace.get(MODEL_KEY):
        return {decision["action"]: choices["deploy"], decision["item"]: replace[MODEL_KEY], decision["replaced"]: True}
    owned = known.get(names["records"]["model_id"])
    if owned and known.get(saved["model_sha256"]) == digest:
        return {decision["action"]: choices["unchanged"], decision["item"]: owned}
    if owned and known.get(saved["model_pending_sha256"]) == digest:
        return {decision["action"]: choices["refresh"], decision["item"]: owned}
    return {decision["action"]: choices["deploy"], **({decision["item"]: owned} if owned else {})}


def _report_choice(known: dict, replace: dict) -> dict:
    names = layout.names()
    decision, report_id = names["decision"], names["preview_state"]["report_id"]
    actions = decision["actions"]
    if replace.get(REPORT_KEY):
        return {decision["action"]: actions["update"], decision["item"]: replace[REPORT_KEY], decision["replaced"]: True}
    return {decision["action"]: actions["update"], decision["item"]: known[report_id]} if known.get(report_id) else {decision["action"]: actions["create"]}


def _deploy_ask(folder: Path, parts: list[dict], workspace_id: str, choice: dict, key: str) -> runs.Ask:
    item_type, name = pbip.identify(Path(folder))
    decision = layout.names()["decision"]
    item = choice.get(decision["item"])
    request, arguments = layout.tools()["requests"]["deploy"], layout.tools()["arguments"]
    return runs.Ask(
        "deploy",
        {arguments["workspace"]: workspace_id, arguments["type"]: item_type, arguments["item"]: item},
        request={request["display_name"]: name, request["payload"]: Path(folder).name},
        payload=(Path(folder).name, parts),
        own=key if item and not choice.get(decision["replaced"]) else None,
        foreign=instructions.text("foreign_item", kind=key, item=item) if choice.get(decision["replaced"]) else None,
        change=instructions.change("update" if item else "create", type=item_type, name=name, item=item),
    )


def _work(home: Path, args) -> target.Work:
    def forget(key: str) -> None:
        known = stored.read(home)
        known.pop(layout.names()["preview_state"]["ids"][key], None)
        stored.write(home, known)

    def write(values: dict) -> None:
        stored.write(home, {**stored.read(home), **values})

    subject = layout.preview_subject(home / stored.WORK_DIR)
    run = runs.Run(
        subject, args.command, command_run.arguments(args), runs.options(args, None), authorization.Authorized(lambda: stored.read(home), write), forget
    )
    return target.Work(run)


def catalog_preview(component: str | None = None, workspace: str | None = None, args=None) -> dict:
    root = catalog_roots.catalog_root()
    return preview(root, None, workspace, [], gallery=True, component=component, args=args)
