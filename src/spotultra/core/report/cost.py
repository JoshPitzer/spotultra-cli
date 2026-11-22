from ... import config
from ...errors import SpecError

MESSAGES_PATH = ("messages", "core", "report.yaml")


def grid_warning(kind: str, title: str, entry: dict, state: dict, rules: dict | None) -> str | None:
    if rules is None:
        return None
    settings = rules.get("grid_cost")
    if not isinstance(settings, dict) or any(settings.get(k) is None for k in ("style", "min_columns", "min_tables")):
        raise SpecError(config.data(*MESSAGES_PATH)["cost"]["grid_cost"])
    if entry.get("style") != settings["style"]:
        return None
    projections = [p for role in state.values() for p in role["projections"]]
    if any("Measure" in p["field"] for p in projections):
        return None
    columns = [p["field"]["Column"] for p in projections if "Column" in p["field"]]
    tables = {c["Expression"]["SourceRef"]["Entity"] for c in columns}
    if len(columns) < int(settings["min_columns"]) or len(tables) < int(settings["min_tables"]):
        return None
    return (
        f"{kind} '{title}': {len(columns)} columns from {len(tables)} tables and no measure make the service enumerate every combination "
        f"(over 100 s per query in earlier runs, and readers wait as long): add a measure, even a row count, or take the columns from one table"
    )
