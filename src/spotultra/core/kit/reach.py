from ...errors import ProjectError
from .. import library
from . import names


def reach(entry: dict | None, connection_type: str, path: str, connection_id: str, readme) -> tuple[str, dict | None]:
    rules, texts = names.route()["manifest"], names.messages()["reach"]
    if entry is None:
        raise ProjectError(texts["no_entry"].format(type=connection_type, readme=readme))
    if rules["files"] not in entry:
        route = texts["pipeline"] if all(key in entry for key in rules["pipeline"]) else texts["unknown"]
        raise ProjectError(route.format(type=connection_type, readme=readme))
    for form in entry[rules["files"]]:
        values = library.path_values(form[rules["path"]], path)
        if values is None:
            continue
        values[rules["connection"]] = connection_id
        if rules["read"] in form:
            return form[rules["read"]].format_map(values), None
        shortcut = names.route()["lakehouse"]["shortcut"]
        return shortcut["read"].format(connection=connection_id), names.filled(form[rules["shortcut"]], values)
    shapes = (form[rules["path"]] for form in entry[rules["files"]])
    raise ProjectError(texts["no_form"].format(type=connection_type, path=path, shapes=names.listed(shapes), readme=readme))
