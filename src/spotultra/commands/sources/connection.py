import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from ... import config, datafiles
from ...core import connection, datasource, library, naming, raw
from ...core.catalog import layout as catalog_layout
from ...core.catalog import roots as catalog_roots
from ...core.discovery import probe as probe_model
from ...core.model import tmdl
from ...core.project import DISCOVERY_DIR, MODEL_FILE, PROBE_DIR, PROFILE_FILE, PROJECT_FILE, WORK_DIR, Project, given_source, is_guid, resolve_source
from ...errors import ProjectError
from ...exchange import instructions, layout, requests, runs
from ..shared import connect, publish, session, state, target
from . import discover as discover_cmd

PROBE_KIND, DISCOVERY_KIND = catalog_layout.NAMING_KINDS[3], catalog_layout.NAMING_KINDS[2]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_SOURCES)["connection"]


def run(args):
    root = catalog_roots.catalog_root()
    names = layout.names()
    arguments, actions = names["arguments"], names["actions"]
    action, connection_id = getattr(args, arguments["action"]), getattr(args, arguments["id"])
    if action is None:
        return listing(root)
    if not connection_id:
        raise ProjectError(instructions.text("connection_needs_id", action=action))
    if not is_guid(connection_id):
        raise ProjectError(
            instructions.text(
                "not_guid",
                where=args.command,
                key=layout.texts()["placeholders"]["connection_id"],
                value=connection_id,
                what=layout.texts()["guid_things"]["connection"],
            )
        )
    replace = publish.replacements(getattr(args, instructions.dest("replace")), (PROBE_KIND, DISCOVERY_KIND))
    work = _work(root, connection_id, args)
    workspace = getattr(args, instructions.dest("workspace"))
    if action == actions["discover"]:
        return discover(
            root,
            connection_id,
            getattr(args, instructions.dest("template")),
            workspace,
            getattr(args, instructions.dest("param")) or [],
            replace,
            work=work,
            source_file=getattr(args, instructions.dest("source_file")),
        )
    if action == actions["probe"]:
        return probe(root, connection_id, workspace, replace, work=work)
    data_source = getattr(args, instructions.dest("data_source"))
    if not data_source:
        raise ProjectError(_texts()["needs_data_source"])
    home = datasource.locate(root, data_source)
    tenant = catalog_roots.tenant()
    [listed] = work.round([runs.Ask("connections")])
    available = listed.answer(names["downloads"]["connection_list"]) or []
    found = [c for c in available if str(c.get(names["members"]["connection_id"])) == connection_id]
    if not found:
        _discard(root, connection_id)
        raise ProjectError(instructions.text("connection_not_listed", connection=connection_id))
    stored = connection.store(root, found[0], home.name, tenant)
    stored[names["result"]["next"]] = (
        f"`spotultra connection` lists stored connections; {datasource.record(home)['name']} now has this connection in {catalog_layout.MAPPING_FILE}"
    )
    return stored


def listing(root: Path) -> list[dict]:
    keys = layout.names()["catalog_report"]
    return [
        {
            **c,
            keys["templates"]: library.templates_for(c.get(keys["type"])),
            keys["probe"]: _probe_summary(root, c[keys["connection"]]),
            keys["profile"]: _profile_summary(root, c[keys["connection"]]),
        }
        for c in connection.listing(root)
    ]


def _probe_summary(root: Path, connection_id: str) -> dict | None:
    keys = layout.names()["connection_record"]
    path = connection.home(root, connection_id) / connection.RECORD_FILE
    info = (raw.read_json(path).get(keys["probe"]) if path.is_file() else None) or None
    shown = [keys[name] for name in ("format", "formats", "template", "reason", "datasets")]
    return {k: info.get(k) for k in shown} if info else None


def profile_choice(root: Path, connection_id: str) -> dict:
    keys = layout.names()["connection_record"]
    path = connection.home(root, connection_id) / connection.RECORD_FILE
    found = raw.read_json(path) if path.is_file() else {}
    profile, probe = found.get(keys["profile"]) or {}, found.get(keys["probe"]) or {}
    found = {keys["template"]: profile.get(keys["template"]) or probe.get(keys["template"]), keys["reason"]: probe.get(keys["reason"])}
    return {k: v for k, v in found.items() if v}


def _profile_summary(root: Path, connection_id: str) -> dict | None:
    if not profiled(root, connection_id):
        return None
    keys = layout.names()["connection_record"]
    info = raw.read_json(connection.home(root, connection_id) / connection.RECORD_FILE).get(keys["profile"]) or {}
    shown = [keys[name] for name in ("template", "params", "source_file")]
    return {keys["profiled_utc"]: info.get(keys["profiled_utc"]), **{k: info[k] for k in shown if k in info}}


def profiled(root: Path, connection_id: str) -> bool:
    return (connection.home(root, connection_id) / PROFILE_FILE).is_file()


def _work(root: Path, connection_id: str, args) -> target.Work:
    folder = connection.home(root, connection_id)
    record = folder / connection.RECORD_FILE

    def read() -> dict:
        return raw.read_json(record) if record.is_file() else {}

    def write(values: dict) -> None:
        raw.write_json(record, {**read(), **values})

    def forget(kind: str) -> None:
        state.forget_kind(_holder(folder), kind)

    subject = layout.connection_subject(connection_id, folder / WORK_DIR)
    return target.Work(runs.Run(subject, args.command, session.arguments(args), runs.options(args, None), session.Authorized(read, write), forget))


def _holder(folder: Path) -> Project:
    return Project(folder, folder.name, "")


def _discard(root: Path, connection_id: str) -> None:
    folder = connection.home(root, connection_id)
    if (folder / connection.RECORD_FILE).is_file():
        return
    shutil.rmtree(folder / WORK_DIR, ignore_errors=True)
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()


def _workspace(given: str | None, stored: dict) -> str:
    record = layout.names()["connection_record"]
    option = instructions.option("workspace")
    chosen = given or (stored.get(record["profile"]) or {}).get(record["workspace"]) or (stored.get(record["probe"]) or {}).get(record["workspace"])
    what = layout.texts()["guid_things"]["workspace"]
    if not chosen:
        raise ProjectError(instructions.text("guid_missing", what=what, option=option))
    if not is_guid(str(chosen)):
        raise ProjectError(instructions.text("not_guid", where=option, key=option, value=chosen, what=what))
    return str(chosen)


def _project_name(source_name: str | None, connection_id: str) -> str:
    names = layout.names()
    return names["connection_project_name"].format(source=source_name, connection=connection_id[: names["limits"]["short_id_chars"]])


def _source_name(root: Path, stored: dict) -> str | None:
    names = layout.names()
    data_source = stored.get(names["connection_record"]["data_source"])
    source_home = root / catalog_layout.DATA_SOURCES_DIR / str(data_source)
    return datasource.record(source_home).get(names["data_source_record"]["name"]) if (source_home / datasource.RECORD_FILE).is_file() else data_source


def _config(template: str, values: dict) -> dict:
    keys = library.spec_keys()[PROJECT_FILE]
    return {keys["template"]: template, keys["params"]: values}


def _as_m(connection_id: str, workspace: str) -> str:
    return instructions.text("source_as_m", connection=connection_id, workspace=workspace)


def discover(
    root: Path,
    connection_id: str,
    template: str | None,
    workspace: str | None,
    params: list[str],
    replace: dict,
    log: Callable[[str], None] | None = None,
    work: target.Work | None = None,
    source_file: str | None = None,
) -> dict:
    names = layout.names()
    record_keys, shown = names["connection_record"], names["result"]
    if template and source_file:
        raise ProjectError(instructions.text("template_or_source_file"))
    folder = connection.home(root, connection_id)
    if not (folder / connection.RECORD_FILE).is_file():
        raise ProjectError(_texts()["not_stored"].format(connection=connection_id))
    stored = raw.read_json(folder / connection.RECORD_FILE)
    workspace = _workspace(workspace, stored)
    record = stored.get(record_keys["connection"]) or {}
    details = record.get(names["members"]["connection_details"]) or {}
    source_name = _source_name(root, stored)
    say = log or (lambda line: print(line, file=sys.stderr))
    if not template and not source_file:
        first = work.decide(names["decisions"]["probe_first"], lambda: not stored.get(record_keys["probe"]))
        info = probe(root, connection_id, workspace, replace, say, work=work)[shown["probe"]] if first else stored.get(record_keys["probe"])
        stored = raw.read_json(folder / connection.RECORD_FILE)
        template = info.get(record_keys["template"])
        if not template:
            raise ProjectError(instructions.text("discover_no_template", reason=info.get(record_keys["reason"]), source=_as_m(connection_id, workspace)))
        say(_texts()["template_reason"].format(template=template, reason=info.get(record_keys["reason"])))
    values = library.connection_params(template, details.get(names["members"]["details_path"]) or "") if template and not params else {}
    values.update(session.params(params))
    file, given = session.source_file(source_file, values) if source_file else (None, None)
    source_config = given_source(given) if given is not None else _config(template, values)
    project = Project(folder, _project_name(source_name, connection_id), workspace, source_config, connection_id)
    result = discover_cmd.run(project, work, say, replace)
    draft = folder / MODEL_FILE
    if draft.is_file():
        (project.work / DISCOVERY_DIR).mkdir(parents=True, exist_ok=True)
        shutil.move(str(draft), str(project.work / DISCOVERY_DIR / names["work_files"]["model_draft"]))
    model_id = result.get(names["records"]["model_id"])
    removed = None
    if model_id and not result.get(shown["reused"]):
        [removed] = work.round([publish.delete_ask(target.ModelTarget(workspace, model_id, DISCOVERY_KIND))])
        removed.ok()
    deleted = removed is not None
    if deleted:
        say(_texts()["discovery_deleted"].format(model=model_id))
    definition = (
        project.work
        / DISCOVERY_DIR
        / names["item_folder"].format(name=naming.item(DISCOVERY_KIND, project.dir, project.name), type=layout.item_type(DISCOVERY_KIND))
    )
    profile = {
        record_keys["profiled_utc"]: config.now(),
        **(
            {record_keys["source"]: given, record_keys["source_file"]: str(file)}
            if given is not None
            else {record_keys["template"]: template, record_keys["params"]: values}
        ),
        record_keys["workspace"]: workspace,
        record_keys["model_id"]: model_id,
        record_keys["deleted"]: deleted,
        record_keys["definition"]: str(definition) if definition.is_dir() else None,
        record_keys["tables"]: result.get(shown["tables"]),
    }

    def recorded() -> None:
        state.forget_kind(project, DISCOVERY_KIND)
        raw.write_json(folder / connection.RECORD_FILE, {**raw.read_json(folder / connection.RECORD_FILE), record_keys["profile"]: profile})

    if removed is None:
        recorded()
    else:
        work.apply(removed, recorded)
    return {
        shown["connection"]: connection_id,
        shown["data_source"]: source_name,
        **({shown["source"]: given, shown["source_file"]: str(file)} if given is not None else {shown["template"]: template, shown["params"]: values}),
        shown["workspace"]: workspace,
        shown["profile"]: str(folder / PROFILE_FILE),
        shown["tables"]: result.get(shown["tables"]),
        shown["joins"]: result.get(shown["joins"]),
        shown["deleted"]: deleted,
        shown["definition"]: profile[record_keys["definition"]],
        shown["next"]: "`spotultra catalog` for the next step; the profile is the schema and values as this connection sees them; run this again to refresh it",
    }


def probe(
    root: Path,
    connection_id: str,
    workspace: str | None,
    replace: dict | None = None,
    log: Callable[[str], None] | None = None,
    work: target.Work | None = None,
) -> dict:
    names = layout.names()
    record_keys, shown, dataset_keys = names["connection_record"], names["result"], names["probe_dataset"]
    folder = connection.home(root, connection_id)
    if not (folder / connection.RECORD_FILE).is_file():
        raise ProjectError(_texts()["not_stored"].format(connection=connection_id))
    stored = raw.read_json(folder / connection.RECORD_FILE)
    workspace = _workspace(workspace, stored)
    record = stored.get(record_keys["connection"]) or {}
    details = record.get(names["members"]["connection_details"]) or {}
    connection_type = details.get(names["members"]["details_type"])
    template_name = next(
        (name for name, t in library.sources().items() if ((t.get("connection") or {}).get("type") or "").lower() == (connection_type or "").lower()), None
    )
    if template_name is None:
        raise ProjectError(instructions.text("probe_unbound", type=connection_type, source=_as_m(connection_id, workspace)))
    source_name = _source_name(root, stored)
    values = library.connection_params(template_name, details.get(names["members"]["details_path"]) or "")
    project = Project(folder, _project_name(source_name, connection_id), workspace, _config(template_name, values), connection_id)
    say = log or (lambda line: print(line, file=sys.stderr))
    rows, removed, item_id = _run_probe(
        project, probe_model.model(naming.item(PROBE_KIND, project.dir, project.name), resolve_source(project)["expressions"]), replace or {}, say, work
    )
    summary = probe_model.summarize(rows)
    chosen, reason = probe_model.choose_template(connection_type, summary)
    texts = _texts()
    formats = config.listed(texts["probe_format"].format(format=k, count=v) for k, v in summary[record_keys["formats"]].items())
    say(texts["probe"].format(entries=summary[record_keys["entries"]], reason=reason, formats=formats or texts["no_formats"]))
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
    say(layout.texts()["progress"]["probe_deleted"].format(item=item_id, entries=len(rows)))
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
        else told["unchosen"].format(command=command, source=_as_m(connection_id, workspace)),
    }


def _run_probe(project: Project, model, replace: dict, say: Callable[[str], None], work: target.Work) -> tuple[list[dict], object, str]:
    workspace = project.workspace
    folder = tmdl.write(model, project.work / PROBE_DIR)
    ask, parts, name = publish.deploy_ask(work, lambda: publish.deploy_decision(project, PROBE_KIND, workspace, replace), PROBE_KIND, workspace, folder)
    item = ask.arguments["item"] or runs.Later(ask, "item_id")
    deployed, sources, connections = work.round([ask, *connect.reads(item, workspace, PROBE_KIND)])
    item_id = publish.recorded_deploy(project, work, deployed, PROBE_KIND, name, workspace, parts)
    found = target.ModelTarget(workspace, item_id, PROBE_KIND)
    made = publish.bind_and_refresh(project, work, found, connect.plan(sources, connections, project), True, True, PROBE_KIND)
    names = layout.names()
    binding = names["result"]["binding"]
    for bound in made[names["result"]["connections"]]:
        say(instructions.text("discover_connection", path=bound[binding["path"]], connection=bound[binding["connection"]]))
    discover_cmd.completed(made[names["result"]["refresh"]])
    queries = requests.Queries().folders("probe")
    file = queries.named(
        "probe",
        str(names["queries"]["probe_file"]),
        config.data(*datafiles.LANGUAGES_DAX)["requests"]["evaluate_table"].format(table=probe_model.settings()["table"]),
        PROBE_KIND,
    )
    [listed] = work.round([runs.Ask("queries", found.arguments(), request=queries.request(), own=PROBE_KIND)])
    rows = listed.rows(file)
    [removed] = work.round([publish.delete_ask(found)])
    removed.ok()
    return rows, removed, item_id


def register(command) -> None:
    names = layout.names()
    actions = names["actions"]
    c = command("connection", project=False, exchange=True)
    c.arg(names["arguments"]["action"], nargs="?", choices=[actions["add"], actions["probe"], actions["discover"]])
    c.arg(names["arguments"]["id"], nargs="?")
    c.arg(instructions.option("data_source"))
    c.arg(instructions.option("template"))
    c.arg(instructions.option("workspace"))
    c.arg(instructions.option("param"), action="append", default=[], metavar="NAME=VALUE")
    c.arg(instructions.option("source_file"), metavar=layout.texts()["metavars"]["source_file"])
    c.replace()


def invoke(args):
    return run(args)
