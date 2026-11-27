from ..... import config, datafiles
from .....exchange import layout


def messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["visuals"]["visual_catalog"]


def keys() -> dict:
    return layout.names()["template_library"]


def summary(library) -> dict:
    result = library.summary()
    components = keys()["summary"]["components"]
    result[components] = [{key: entry[key] for key in ("id", "native", "bindings") if key in entry} for entry in result.get(components, [])]
    return result
