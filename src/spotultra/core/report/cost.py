def grid_warning(kind: str, title: str, entry: dict, state: dict, rules: dict | None) -> str | None:
    settings = (rules or {}).get("grid_cost") or {}
    if not settings or entry.get("style") != settings.get("style"):
        return None
    projections = [p for role in state.values() for p in role["projections"]]
    if any("Measure" in p["field"] for p in projections):
        return None
    columns = [p["field"]["Column"] for p in projections if "Column" in p["field"]]
    tables = {c["Expression"]["SourceRef"]["Entity"] for c in columns}
    if len(columns) < int(settings.get("min_columns", 0)) or len(tables) < int(settings.get("min_tables", 0)):
        return None
    return (
        f"{kind} '{title}': {len(columns)} columns from {len(tables)} tables and no measure make the service enumerate every combination "
        f"(over 100 s per query in earlier runs, and readers wait as long): add a measure, even a row count, or take the columns from one table"
    )
