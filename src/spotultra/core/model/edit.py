import copy

from ... import config
from ...errors import SpecError
from .editing import changes, relationships, renames
from .parsing import terms

EDIT_PATH = ("model", "edit.yaml")
DEVELOP_MESSAGES = ("messages", "develop.yaml")
_HANDLERS = {
    "rename_table": renames.rename_table,
    "rename_column": renames.rename_column,
    "set_measure": changes.set_measure,
    "set_column": changes.set_column,
    "unset_column": changes.unset_column,
    "put_column": changes.put_column,
    "put_table": changes.put_table,
    "remove": changes.remove,
    "activate": relationships.activate,
    "deactivate": relationships.deactivate,
    "add_relationship": relationships.add_relationship,
    "remove_relationship": relationships.remove_relationship,
    "set_expression": changes.set_expression,
    "set": changes.set_scalar,
}


def _forms() -> dict:
    texts, names = terms.texts(), config.data(*EDIT_PATH)["operations"]
    put_table = texts["edit"]["put_table"].format(forms=texts["joins"]["either"].join(terms.keys()["forms"]))
    return {names[key]: put_table if key == "put_table" else texts["edit"]["forms"][key] for key in _HANDLERS}


OPERATIONS = {config.data(*EDIT_PATH)["operations"][key]: handler for key, handler in _HANDLERS.items()}
FORMS = _forms()


def apply(model: dict, operations: list[dict]) -> tuple[dict, list[str]]:
    texts = terms.texts()["edit"]
    if not isinstance(model, dict) or not isinstance(model.get(terms.keys()["tables"]), dict):
        raise SpecError(texts["model_needs"])
    if not isinstance(operations, list) or not operations:
        raise SpecError(texts["operations_needed"])
    out, changes = copy.deepcopy(model), []
    for i, op in enumerate(operations, 1):
        name, args = _operation(i, op)
        try:
            changes.append(texts["change"].format(number=i, operation=name, change=OPERATIONS[name](out, args)))
        except SpecError as e:
            raise SpecError(config.data(*DEVELOP_MESSAGES)["edit"]["operation"].format(number=i, operation=name, error=e)) from None
    return out, changes


def _operation(i: int, op) -> tuple[str, object]:
    texts = terms.texts()
    if not isinstance(op, dict) or len(op) != 1:
        raise SpecError(texts["edit"]["one_mapping"].format(number=i, operation=op))
    name, args = next(iter(op.items()))
    if name not in OPERATIONS:
        raise SpecError(texts["edit"]["unknown_operation"].format(number=i, name=name, operations=texts["joins"]["list"].join(OPERATIONS)))
    return name, args
