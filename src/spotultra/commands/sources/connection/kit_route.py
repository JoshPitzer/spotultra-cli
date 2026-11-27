import re
import sys
from collections.abc import Callable
from pathlib import Path

import yaml

from .... import config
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
from . import context, kit_items, kit_passes, kit_profile, kit_state, messages


def _fabric(answer) -> bool:
    rules = kit_names.route()["capacity"]
    capacity = (answer.answer(layout.names()["downloads"]["workspace"]) or {}).get(rules["workspace_capacity"])
    if not capacity:
        return False
    listed = runs.read("capacities").values.get(layout.tools()["values"]["capacities"]) or []
    sku = next((c.get(rules["sku"]) for c in listed if str(c.get(rules["id"])) == str(capacity)), None)
    return bool(sku and re.fullmatch(rules["fabric_sku"], str(sku)))


def _reached(root: Path, connection_id: str, connection_type: str, path: str) -> tuple[str, dict | None, list[str] | None]:
    old = catalog_install.stale(root)
    if old:
        raise ProjectError(messages.texts()["kit_shipped"].format(files=config.listed(str(p) for p in old)))
    held = entries.entry(root, connection_type)
    if held is not None:
        origin, entry = held
        problems = validate.entry_problems(root, files.manifest_path(files.folders(root)[origin]), connection_type, entry)
        if problems:
            raise SpecError(config.listed(problems))
    readme = root / catalog_layout.PROFILING_DIR / catalog_layout.README_FILE
    forms, route = (entries.forms(held[1]), entries.route_of(held[1])) if held else (None, None)
    read, shortcut = reach.reach(forms, route, connection_type, path, connection_id, readme)
    return read, shortcut, entries.contents(root, held[1])


def _run_settings(root: Path) -> dict:
    given = request.run_settings(settings.discovery())
    shipped = request.run_settings(yaml.safe_load((packaged.settings_source() / catalog_layout.DISCOVERY_FILE).read_text()))
    lacking = request.missing(given, shipped)
    if lacking:
        path = root / catalog_layout.SETTINGS_DIR / catalog_layout.DISCOVERY_FILE
        raise ProjectError(messages.texts()["kit_settings"].format(path=path, keys=config.listed(lacking)))
    return request.kept(given, shipped)


def _told(result: dict, say) -> None:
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


def discover(root: Path, connection_id: str, stored: dict, given: str | None, refresh: bool, work, log: Callable[[str], None] | None = None) -> dict | None:
    route, names = kit_names.route(), layout.names()
    recorded = kit_state.workspace(root, list(route["kinds"].values()))
    chosen = given or recorded
    if not chosen:
        return None
    [found] = work.round([target.workspace_ask(chosen)])
    if not work.decide(names["decisions"]["kit_route"], lambda: _fabric(found)):
        return None
    if recorded and chosen != recorded:
        raise ProjectError(messages.texts()["kit_workspace"].format(recorded=recorded, given=chosen, state=kit_state.path(root)))
    say = log or (lambda line: print(line, file=sys.stderr))
    record = stored.get(names["connection_record"]["connection"]) or {}
    details = record.get(names["members"]["connection_details"]) or {}
    connection_type, path = str(details.get(names["members"]["details_type"]) or ""), str(details.get(names["members"]["details_path"]) or "")
    read, shortcut, contents = _reached(root, connection_id, connection_type, path)
    held = request.store(connection_id, str(record.get(names["members"]["connection_name"]) or ""), details, contents)
    run_settings = _run_settings(root)
    work.run.authorization, work.run.forget = kit_state.authorization(root), kit_state.forget(root)
    items = kit_items.items(root, work, chosen, say)
    if shortcut is not None:
        kit_passes.shortcut(work, chosen, items[route["kinds"]["lakehouse"]], connection_id, shortcut)
    given = (connection_id, chosen, items, read, run_settings, held)
    plan = kit_passes.run_pass(work, route["size_only_pass"], *given, refresh=refresh)
    _told(plan, say)
    if not _shown(work, connection_id) or not work.run.given.approved:
        raise kit_passes.pause(work, plan, chosen, context.source_name(root, stored) or connection_id)
    if kit_result.stored(plan) is None:
        measured = kit_passes.run_pass(work, route["measure_pass"], *given)
        plan = kit_passes.run_pass(work, route["joins_pass"], *given, joins=request.join_checks(kit_profile.candidates(measured)))
        _told(plan, say)
    return kit_profile.write(root, connection_id, stored, connection_type, path, plan, say)
