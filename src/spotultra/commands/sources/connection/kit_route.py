import re
import sys
from collections.abc import Callable
from pathlib import Path

from .... import config, yamltext
from ....core import settings
from ....core.catalog import install as catalog_install
from ....core.catalog import layout as catalog_layout
from ....core.catalog import packaged
from ....core.kit import names as kit_names
from ....core.kit import reach, request
from ....core.kit import result as kit_result
from ....core.profiling import entries, files, validate
from ....errors import ProjectError, SpecError
from ....exchange import layout, runs
from ...shared import target
from . import context, identity, kit_items, kit_passes, kit_profile, kit_relationships, kit_source, kit_state, messages


def _fabric(answer) -> bool:
    rules = kit_names.route()["capacity"]
    capacity = (answer.answer(layout.names()["downloads"]["workspace"]) or {}).get(rules["workspace_capacity"])
    if not capacity:
        return False
    listed = runs.read("capacities").values.get(layout.tools()["values"]["capacities"]) or []
    sku = next((c.get(rules["sku"]) for c in listed if str(c.get(rules["id"])) == str(capacity)), None)
    return bool(sku and re.fullmatch(rules["fabric_sku"], str(sku)))


def checked_entry(root: Path, connection_type: str) -> dict | None:
    old = catalog_install.stale(root)
    if old:
        raise ProjectError(messages.texts()["kit_shipped"].format(files=config.listed(str(p) for p in old)))
    held = entries.entry(root, connection_type)
    if held is None:
        return None
    origin, entry = held
    problems = validate.entry_problems(root, files.manifest_path(files.folders(root)[origin]), connection_type, entry)
    if problems:
        raise SpecError(config.listed(problems))
    return entry


def reached(root: Path, entry: dict | None, connection_id: str, connection_type: str, path: str) -> tuple[str, dict | None]:
    readme = root / catalog_layout.PROFILING_DIR / catalog_layout.README_FILE
    return reach.reach(entries.forms(entry) if entry else None, connection_type, path, connection_id, readme)


def _run_settings(root: Path, discovery: dict) -> dict:
    given = request.run_settings(discovery)
    shipped = request.run_settings(yamltext.read(packaged.settings_source() / catalog_layout.DISCOVERY_FILE))
    budget = kit_names.route()["settings"]["budget"]
    given = {**given, budget: {"limit_scan_by_memory": shipped[budget]["limit_scan_by_memory"], **(given.get(budget) or {})}}
    lacking = request.missing(given, shipped)
    if lacking:
        path = root / catalog_layout.SETTINGS_DIR / catalog_layout.DISCOVERY_FILE
        raise ProjectError(messages.texts()["kit_settings"].format(path=path, keys=config.listed(lacking)))
    kept = request.kept(given, shipped)
    keys = kit_names.route()["settings"]
    kept[keys["budget"]][keys["sample_rows"]] = settings.sample_rows(discovery)
    return kept


def _told(result: dict, say) -> None:
    for reason in (result.get("transport_errors") or {}).values():
        say(reason)
    paths, failed = kit_result.skipped(result), kit_result.index_error(result)
    if paths:
        say(messages.texts()["kit_skipped"].format(paths=config.listed(paths)))
    if failed:
        say(messages.texts()["kit_index"].format(error=failed))


def _shown(work, connection_id: str) -> bool:
    fresh = []
    plan = request.run_id(connection_id, kit_names.route()["size_only_pass"])
    work.decide(layout.names()["decisions"]["kit_plan"], lambda: fresh.append(plan) or plan)
    return not fresh


def discover(
    root: Path, connection_id: str, stored: dict, given: str | None, refresh: bool, work, log: Callable[[str], None] | None = None, *, relationships=()
) -> tuple[dict | None, identity.Read | None]:
    recorded = kit_state.workspace(root, list(kit_names.route()["kinds"].values()))
    chosen = given or recorded
    if not chosen:
        return None, None
    [found] = work.round([target.workspace_ask(chosen)])
    read = identity.Read(chosen, found)
    if not work.decide(layout.names()["decisions"]["kit_route"], lambda: _fabric(found)):
        return None, read
    identity.refuse(stored, read)
    return _profiled(root, connection_id, stored, chosen, recorded, refresh, work, log, relationships), read


def _profiled(root: Path, connection_id: str, stored: dict, chosen: str, recorded: str | None, refresh: bool, work, log, relationships) -> dict:
    route, names = kit_names.route(), layout.names()
    if recorded and chosen != recorded:
        raise ProjectError(messages.texts()["kit_workspace"].format(recorded=recorded, given=chosen, state=kit_state.path(root)))
    say = log or (lambda line: print(line, file=sys.stderr))
    record = stored.get(names["connection_record"]["connection"]) or {}
    details = record.get(names["members"]["connection_details"]) or {}
    connection_type, path = str(details.get(names["members"]["details_type"]) or ""), str(details.get(names["members"]["details_path"]) or "")
    entry = checked_entry(root, connection_type)
    through_source = entry is not None and entries.route_of(entry) == route["source_route"]
    read, shortcut = (None, None) if through_source else reached(root, entry, connection_id, connection_type, path)
    held = request.store(connection_id, str(record.get(names["members"]["connection_name"]) or ""), details, entries.contents(root, entry))
    discovery = settings.discovery(root)
    run_settings, source_name = _run_settings(root, discovery), context.source_name(root, stored) or connection_id
    if through_source:
        return _source(
            root, work, chosen, connection_id, stored, connection_type, path, entry, source_name, held, run_settings, discovery, refresh, say, relationships
        )
    preferences = discovery.get("file_profiles", {})
    if not isinstance(preferences, dict) or not isinstance(preferences.get(connection_id, {}), dict):
        raise SpecError(messages.texts()["invalid_file_profiles"])
    run_settings["file_profiles"] = preferences.get(connection_id, {})
    work.run.authorization, work.run.forget = kit_state.authorization(root), kit_state.forget(root, connection_id)
    items = kit_items.items(root, work, chosen, say)
    if shortcut is not None:
        kit_passes.shortcut(work, chosen, items[route["kinds"]["lakehouse"]], connection_id, shortcut)
    given = (connection_id, chosen, items, read, run_settings, held)
    plan = kit_passes.run_pass(work, route["size_only_pass"], *given, refresh=refresh)
    _told(plan, say)
    if not _shown(work, connection_id) or not work.run.given.approved:
        raise kit_passes.pause(work, plan, chosen, source_name)
    if kit_result.stored(plan) is None:
        approved = {row["source"]: row.get("read_scope") for row in kit_result.tables(plan)}
        measured = kit_passes.run_pass(work, route["measure_pass"], *given, approved_reads=approved)
        inferred = kit_relationships.candidates(measured)
        checks = kit_relationships.checks_for_request(measured, relationships, inferred)
        plan = kit_passes.run_pass(work, route["joins_pass"], *given, joins=checks, approved_reads=approved)
        _told(plan, say)
    with work.run.retry_local_failure():
        return kit_profile.write(root, connection_id, stored, connection_type, path, plan, kit_relationships.related(plan, relationships), say)


def _source(
    root: Path,
    work,
    workspace: str,
    connection_id: str,
    stored: dict,
    connection_type: str,
    path: str,
    entry: dict,
    name: str,
    held: dict,
    run_settings: dict,
    discovery: dict,
    refresh: bool,
    say,
    relationships,
) -> dict:
    file = entry[layout.names()["profiling_manifest"]["source"]]
    _, problems = validate.source(root, file, request.flat_settings(discovery))
    if problems:
        raise SpecError(config.listed(problems))
    setup = kit_source.setup(root, entry, connection_type, name)
    work.run.authorization, work.run.forget = kit_state.authorization(root), kit_state.forget(root, connection_id)
    items = kit_items.items(root, work, workspace, say)
    asked = (run_settings, discovery[kit_names.route()["settings"]["sample_rows"]], held, refresh)
    source = kit_source.Source(root, work, workspace, items, connection_id, setup, asked, say, mappings=relationships)
    source.pipeline(entry, kit_source.slot_values(entry, path))
    plan = source.plan()
    _told(plan, say)
    if not _shown(work, connection_id) or not work.run.given.approved:
        raise kit_passes.source_pause(work, plan, workspace, name, source.left, request.join_cap(run_settings))
    if kit_result.stored(plan) is None:
        plan = source.measure(name, plan)
        _told(plan, say)
    with work.run.retry_local_failure():
        return kit_profile.write(root, connection_id, stored, connection_type, path, plan, source.related(plan), say, source.done)
