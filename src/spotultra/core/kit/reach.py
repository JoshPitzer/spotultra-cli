from ...errors import ProjectError
from .. import library
from . import names


def reach(forms: list | None, route: str | None, connection_type: str, path: str, connection_id: str, readme) -> tuple[str, dict | None]:
    keys, texts = library.exchange_names()["profiling_manifest"], names.messages()["reach"]
    if forms is None:
        text = texts["no_entry"] if route is None else texts["other_route"]
        raise ProjectError(text.format(type=connection_type, route=route, readme=readme))
    for form in forms:
        values = library.path_values(form[keys["path"]], path)
        if values is None:
            continue
        values[keys["connection"]] = connection_id
        if keys["read"] in form:
            return form[keys["read"]].format_map(values), None
        shortcut = names.route()["lakehouse"]["shortcut"]
        return shortcut["read"].format(connection=connection_id), names.filled(form[keys["shortcut"]], values)
    shapes = (form[keys["path"]] for form in forms)
    raise ProjectError(texts["no_form"].format(type=connection_type, path=path, shapes=names.listed(shapes), readme=readme))
