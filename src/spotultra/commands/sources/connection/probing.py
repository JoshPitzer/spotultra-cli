import sys
from collections.abc import Callable
from pathlib import Path

from .... import config, datafiles
from ....core import connection, library, raw
from ....core.catalog.layout import PROBE_KIND
from ....core.discovery import probe as probe_model
from ....core.model import tmdl
from ....core.project import PROBE_DIR, Project, resolve_source
from ....errors import ProjectError, ServiceError
from ....exchange import instructions, layout, requests, runs
from ...shared import catalog_context, connect, state, target
from ...shared.publish import bind_refresh, deploying, removal
from .. import discover as discover_cmd
from . import context, identity, messages, temporary


def probe(
    root: Path,
    connection_id: str,
    workspace: str | None,
    replace: dict | None = None,
    log: Callable[[str], None] | None = None,
    work: target.Work | None = None,
    known: identity.Read | None = None,
) -> dict:
    names = layout.names()
    record_keys, shown, dataset_keys = names["connection_record"], names["result"], names["probe_dataset"]
    folder = connection.home(root, connection_id)
    if not (folder / connection.RECORD_FILE).is_file():
        raise ProjectError(messages.texts()["not_stored"].format(connection=connection_id))
    stored = raw.read_json(folder / connection.RECORD_FILE)
    workspace = context.workspace(workspace, stored)
    record = stored.get(record_keys["connection"]) or {}
    details = record.get(names["members"]["connection_details"]) or {}
    connection_type = details.get(names["members"]["details_type"])
    templates, definition = library.sources(), library.probe()
    template_name = next(
        (name for name, t in templates.items() if ((t.get("connection") or {}).get("type") or "").lower() == (connection_type or "").lower()), None
    )
    if template_name is None:
        raise ProjectError(instructions.text("probe_unbound", type=connection_type, source=context.as_m(connection_id, workspace)))
    identity.check(work, stored, workspace, known)
    source_name = context.source_name(root, stored)
    values = library.connection_params(template_name, details.get(names["members"]["details_path"]) or "")
    project = Project(
        folder, context.project_name(source_name, connection_id), workspace, context.template_config(template_name, values), connection_id, catalog=root
    )
    say = log or (lambda line: print(line, file=sys.stderr))
    model = probe_model.model(
        catalog_context.item(PROBE_KIND, catalog_context.root(project), project.name),
        resolve_source(project, templates=templates)["expressions"],
        conf=definition,
    )
    try:
        rows, removed, item_id = _run_probe(project, model, replace or {}, say, work, definition)
    except ServiceError as error:
        raise temporary.failed(project, work, PROBE_KIND, error) from None
    summary = probe_model.summarize(rows, conf=definition)
    chosen, reason = probe_model.choose_template(connection_type, summary, templates=templates)
    texts = messages.texts()
    formats = config.listed(texts["probe_format"].format(format=k, count=v) for k, v in summary[record_keys["formats"]].items())
    say(texts["probe"].format(entries=summary[record_keys["entries"]], reason=reason, formats=formats or texts["no_formats"]))
    found = _recorded_probe(project, names, record_keys, folder, work, workspace, connection_type, summary, chosen, reason, rows, removed)
    say(layout.texts()["progress"]["probe_deleted"].format(item=item_id, entries=len(rows)))
    return _probe_result(connection_id, source_name, workspace, folder, record_keys, shown, dataset_keys, summary, chosen, found)


def _recorded_probe(project, names, record_keys, folder, work, workspace, connection_type, summary, chosen, reason, rows, removed) -> dict:
    contents = project.work / PROBE_DIR / names["work_files"]["probe_contents"]
    found = {
        record_keys["probed_utc"]: config.now(),
        record_keys["workspace"]: workspace,
        record_keys["entries"]: summary[record_keys["entries"]],
        record_keys["formats"]: summary[record_keys["formats"]],
        record_keys["format"]: summary[record_keys["format"]],
        record_keys["datasets"]: len(summary[record_keys["datasets"]]),
        record_keys["template"]: chosen,
        record_keys["reason"]: reason,
        record_keys["contents"]: str(contents),
    }

    def recorded() -> None:
        state.forget_kind(project, PROBE_KIND)
        contents.parent.mkdir(parents=True, exist_ok=True)
        raw.write_json(
            contents,
            {
                record_keys["probed_utc"]: config.now(),
                record_keys["workspace"]: workspace,
                record_keys["connection_type"]: connection_type,
                **summary,
                record_keys["template"]: chosen,
                record_keys["reason"]: reason,
                record_keys["rows"]: rows,
            },
        )
        raw.write_json(folder / connection.RECORD_FILE, {**raw.read_json(folder / connection.RECORD_FILE), record_keys["probe"]: found})

    work.apply(removed, recorded)
    return found


def _probe_result(connection_id, source_name, workspace, folder, record_keys, shown, dataset_keys, summary, chosen, found) -> dict:
    stored = raw.read_json(folder / connection.RECORD_FILE)
    told = layout.texts()["connection_next"]
    command = told["discover"].format(connection=connection_id, workspace=workspace)
    return {
        shown["connection"]: connection_id,
        shown["data_source"]: source_name,
        shown["probe"]: stored.get(record_keys["probe"]) or found,
        shown["datasets"]: [
            {dataset_keys["name"]: d[dataset_keys["name"]], dataset_keys["format"]: d[dataset_keys["format"]]} for d in summary[record_keys["datasets"]]
        ],
        shown["workspace"]: workspace,
        shown["next"]: told["chosen"].format(command=command, template=chosen)
        if chosen
        else told["unchosen"].format(command=command, source=context.as_m(connection_id, workspace)),
    }


def _run_probe(project: Project, model, replace: dict, say: Callable[[str], None], work: target.Work, definition: dict) -> tuple[list[dict], object, str]:
    workspace = project.workspace
    folder = tmdl.write(model, project.work / PROBE_DIR)
    ask, parts, name = deploying.deploy_ask(work, lambda: deploying.deploy_decision(project, PROBE_KIND, workspace, replace), PROBE_KIND, workspace, folder)
    item = ask.arguments["item"] or runs.Later(ask, "item_id")
    deployed, sources, connections = work.round([ask, *connect.reads(item, workspace, PROBE_KIND)])
    item_id = deploying.recorded_deploy(project, work, deployed, PROBE_KIND, name, workspace, parts)
    found = target.ModelTarget(workspace, item_id, PROBE_KIND)
    made = bind_refresh.bind_and_refresh(project, work, found, connect.plan(sources, connections, project), True, True, PROBE_KIND)
    names = layout.names()
    binding = names["result"]["binding"]
    for bound in made[names["result"]["connections"]]:
        say(instructions.text("discover_connection", path=bound[binding["path"]], connection=bound[binding["connection"]]))
    discover_cmd.completed(made[names["result"]["refresh"]])
    queries = requests.Queries().folders("probe")
    file = queries.named(
        "probe",
        str(names["queries"]["probe_file"]),
        config.data(*datafiles.LANGUAGES_DAX)["requests"]["evaluate_table"].format(table=definition["table"]),
        PROBE_KIND,
    )
    [listed] = work.round([runs.Ask("queries", found.arguments(), request=queries.request(), own=PROBE_KIND)])
    rows = listed.rows(file)
    [removed] = work.round([removal.delete_ask(found)])
    removed.ok()
    return rows, removed, item_id
