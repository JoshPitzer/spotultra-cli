from ... import config
from ...errors import SpecError

MESSAGES_PATH = ("messages", "core", "report.yaml")
PBIR_PATH = ("formats", "pbir.yaml")


def grid_warning(kind: str, title: str, entry: dict, state: dict, rules: dict | None) -> str | None:
    if rules is None:
        return None
    settings = rules.get("grid_cost")
    if not isinstance(settings, dict) or any(settings.get(k) is None for k in ("style", "min_columns", "min_tables")):
        raise SpecError(config.data(*MESSAGES_PATH)["cost"]["grid_cost"])
    if entry.get("style") != settings["style"]:
        return None
    vocab = config.data(*PBIR_PATH)
    query, field = vocab["query"], vocab["projection"]["field"]
    projections = [p for role in state.values() for p in role[vocab["visual_query"]["projections"]]]
    if any(query["measure"] in p[field] for p in projections):
        return None
    columns = [p[field][query["column"]] for p in projections if query["column"] in p[field]]
    tables = {c[query["expression"]][query["source_ref"]][query["entity"]] for c in columns}
    if len(columns) < int(settings["min_columns"]) or len(tables) < int(settings["min_tables"]):
        return None
    return config.data(*MESSAGES_PATH)["cost"]["grid_warning"].format(kind=kind, title=title, columns=len(columns), tables=len(tables))
