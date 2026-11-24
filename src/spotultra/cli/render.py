import json

from .. import config, datafiles
from ..commands.shared.session import vocabulary


def render(result, args) -> str:
    if isinstance(result, str):
        return result
    if getattr(args, vocabulary.dest("json")):
        return json.dumps(result, indent=vocabulary.exchange_names()["output"]["json_indent"], default=str)
    renderer = getattr(args, "renderer", None)
    if renderer:
        return renderer(result, args)
    return config.listed(_lines(result))


def _lines(value, pad: str = "", seconds: bool = False) -> list[str]:
    if isinstance(value, list):
        return [line for x in value for line in _item(x, pad)]
    marks = config.data(*datafiles.MESSAGES_CLI)["render"]
    stages = vocabulary.exchange_names()["result"]["stages"]
    out = []
    for k, v in value.items():
        if isinstance(v, (dict, list)) and v:
            out += [marks["heading"].format(pad=pad, key=k), *_lines(v, pad + marks["indent"], k == stages)]
        else:
            out.append(marks["seconds"].format(pad=pad, key=k, value=v) if seconds and isinstance(v, float) else marks["line"].format(pad=pad, key=k, value=v))
    return out


def _item(value, pad: str) -> list[str]:
    marks = config.data(*datafiles.MESSAGES_CLI)["render"]
    if not isinstance(value, dict):
        return [pad + marks["bullet"] + str(value)]
    inner = pad + marks["indent"]
    first, *rest = _lines(value, inner) or [inner]
    return [pad + marks["bullet"] + first[len(inner) :], *rest]
