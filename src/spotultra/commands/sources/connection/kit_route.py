import re
import sys
from collections.abc import Callable
from pathlib import Path

from ....core import settings
from ....core.catalog import layout as catalog_layout
from ....core.kit import names as kit_names
from ....core.kit import reach
from ....core.profiling import entries
from ....exchange import layout, runs
from ...shared import target
from . import context, kit_items, kit_passes, kit_profile, kit_state


def _fabric(answer, workspace: str) -> bool:
    rules = kit_names.route()["capacity"]
    capacity = (answer.answer(layout.names()["downloads"]["workspace"]) or {}).get(rules["workspace_capacity"])
    if not capacity:
        return False
    listed = runs.read("capacities").values.get(layout.tools()["values"]["capacities"]) or []
    sku = next((c.get(rules["sku"]) for c in listed if str(c.get(rules["id"])) == str(capacity)), None)
    return bool(sku and re.fullmatch(rules["fabric_sku"], str(sku)))


def discover(root: Path, connection_id: str, stored: dict, given: str | None, work, log: Callable[[str], None] | None = None) -> dict | None:
    route, names = kit_names.route(), layout.names()
    kinds = list(route["kinds"].values())
    chosen = given or kit_state.workspace(root, kinds)
    if not chosen:
        return None
    [found] = work.round([target.workspace_ask(chosen)])
    if not work.decide(names["decisions"]["kit_route"], lambda: _fabric(found, chosen)):
        return None
    say = log or (lambda line: print(line, file=sys.stderr))
    record = stored.get(names["connection_record"]["connection"]) or {}
    details = record.get(names["members"]["connection_details"]) or {}
    connection_type, path = str(details.get(names["members"]["details_type"]) or ""), str(details.get(names["members"]["details_path"]) or "")
    held = entries.entry(root, connection_type)
    readme = root / catalog_layout.PROFILING_DIR / catalog_layout.README_FILE
    read, shortcut = reach.reach(held[1] if held else None, connection_type, path, connection_id, readme)
    work.run.authorization, work.run.forget = kit_state.authorization(root), kit_state.forget(root)
    items = kit_items.items(root, work, chosen)
    if shortcut is not None:
        kit_passes.shortcut(work, chosen, items[route["kinds"]["lakehouse"]], connection_id, shortcut)
    run_settings = settings.discovery()[route["settings"]["section"]]
    plan = kit_passes.run_pass(work, route["size_only_pass"], connection_id, chosen, items, read, run_settings)
    if not work.run.given.approved:
        raise kit_passes.pause(work, plan, chosen, context.source_name(root, stored) or connection_id)
    measured = kit_passes.run_pass(work, route["measure_pass"], connection_id, chosen, items, read, run_settings)
    return kit_profile.write(root, connection_id, stored, connection_type, path, measured, say)
