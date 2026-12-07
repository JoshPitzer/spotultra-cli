import sys
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

from .... import config
from ....core import connection, library, pbip, raw
from ....core.catalog.layout import DISCOVERY_KIND
from ....core.model import tmdl
from ....core.project import DISCOVERY_DIR, PROFILE_FILE, Project, given_source
from ....errors import ProjectError, ServiceError
from ....exchange import instructions, layout
from ...shared import state, target
from ...shared.publish import removal
from ...shared.session import inputs
from .. import discover as discover_cmd
from .. import publication
from . import context, identity, kit_route, messages, temporary
from .probing import probe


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
    refresh: bool = False,
    relationships=(),
) -> dict:
    names = layout.names()
    record_keys, shown = names["connection_record"], names["result"]
    if template and source_file:
        raise ProjectError(instructions.text("template_or_source_file"))
    folder = connection.home(root, connection_id)
    if not (folder / connection.RECORD_FILE).is_file():
        raise ProjectError(messages.texts()["not_stored"].format(connection=connection_id))
    stored = raw.read_json(folder / connection.RECORD_FILE)
    known = None
    if not template and not source_file and not params:
        profiled, known = kit_route.discover(root, connection_id, stored, workspace, refresh or bool(relationships), work, log, relationships=relationships)
        if profiled is not None:
            return profiled
    workspace = context.workspace(workspace, stored)
    known = identity.check(work, stored, workspace, known)
    record = stored.get(record_keys["connection"]) or {}
    details = record.get(names["members"]["connection_details"]) or {}
    source_name = context.source_name(root, stored)
    say = log or (lambda line: print(line, file=sys.stderr))
    template = _discovery_template(root, connection_id, workspace, replace, say, work, names, record_keys, shown, folder, stored, template, source_file, known)
    values = library.connection_params(template, details.get(names["members"]["details_path"]) or "") if template and not params else {}
    values.update(inputs.params(params))
    file, given = inputs.source_file(source_file, values) if source_file else (None, None)
    source_config = given_source(given) if given is not None else context.template_config(template, values)
    project = Project(folder, context.project_name(source_name, connection_id), workspace, source_config, connection_id, catalog=root)
    with ExitStack() as transaction:
        try:
            result = discover_cmd.run(
                project,
                work,
                say,
                replace,
                project.work / DISCOVERY_DIR / names["work_files"]["model_draft"],
                transaction=transaction,
                relationships=relationships,
            )
        except ServiceError as error:
            raise temporary.failed(project, work, DISCOVERY_KIND, error) from None
        model_id, removed, deleted = _discovery_removed(result, names, shown, work, workspace, say)
        transaction.enter_context(publication.restore_on_error(folder / connection.RECORD_FILE))
        with work.run.retry_local_failure():
            profile = _saved_profile(
                project, names, record_keys, shown, folder, work, workspace, given, file, template, values, result, model_id, removed, deleted
            )
    return _discovered(connection_id, source_name, workspace, folder, record_keys, shown, given, file, template, values, result, deleted, profile)


def _discovery_template(
    root, connection_id, workspace, replace, say, work, names, record_keys, shown, folder, stored, template, source_file, known
) -> str | None:
    if not template and not source_file:
        first = work.decide(names["decisions"]["probe_first"], lambda: not stored.get(record_keys["probe"]))
        info = probe(root, connection_id, workspace, replace, say, work=work, known=known)[shown["probe"]] if first else stored.get(record_keys["probe"])
        stored = raw.read_json(folder / connection.RECORD_FILE)
        template = info.get(record_keys["template"])
        if not template:
            raise ProjectError(instructions.text("discover_no_template", reason=info.get(record_keys["reason"]), source=context.as_m(connection_id, workspace)))
        say(messages.texts()["template_reason"].format(template=template, reason=info.get(record_keys["reason"])))
    return template


def _discovery_removed(result, names, shown, work, workspace, say) -> tuple:
    model_id = result.get(names["records"]["model_id"])
    removed = None
    if model_id and not result.get(shown["reused"]):
        [removed] = work.round([removal.delete_ask(target.ModelTarget(workspace, model_id, DISCOVERY_KIND))])
        removed.ok()
    deleted = removed is not None
    if deleted:
        say(messages.texts()["discovery_deleted"].format(model=model_id))
    return model_id, removed, deleted


def _saved_profile(project, names, record_keys, shown, folder, work, workspace, given, file, template, values, result, model_id, removed, deleted) -> dict:
    definition = pbip.folder(project.work / DISCOVERY_DIR, tmdl.ITEM_KIND)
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
        raw.write_json(folder / connection.RECORD_FILE, {**raw.read_json(folder / connection.RECORD_FILE), record_keys["profile"]: profile})
        state.forget_kind(project, DISCOVERY_KIND)

    if removed is None:
        recorded()
    else:
        work.apply(removed, recorded)
    return profile


def _discovered(connection_id, source_name, workspace, folder, record_keys, shown, given, file, template, values, result, deleted, profile) -> dict:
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
        **({"documented_relationships": result["documented_relationships"]} if "documented_relationships" in result else {}),
        shown["next"]: messages.texts()["next_discovered"],
    }
