from ....exchange import instructions, runs
from .. import target


def delete_ask(found: target.ModelTarget, foreign: str | None = None) -> runs.Ask:
    return runs.Ask("delete", found.arguments(), own=found.own, foreign=foreign, change=instructions.change("delete", item=found.model_id))
