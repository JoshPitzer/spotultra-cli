import json

from .. import config

MESSAGES = ("messages", "cli.yaml")


def render(result, args) -> str:
    if isinstance(result, str):
        return result
    if args.json:
        return json.dumps(result, indent=1, default=str)
    text = getattr(args, "text", None)
    if text:
        return text(result, args)
    return "\n".join(_lines(result))


def _lines(value, pad: str = "", seconds: bool = False) -> list[str]:
    if isinstance(value, list):
        return [line for x in value for line in _item(x, pad)]
    out = []
    for k, v in value.items():
        if isinstance(v, (dict, list)) and v:
            out += [f"{pad}{k}:", *_lines(v, pad + "  ", k == "stages")]
        else:
            out.append(f"{pad}{k}: {v:.1f}" if seconds and isinstance(v, float) else f"{pad}{k}: {v}")
    return out


def _item(value, pad: str) -> list[str]:
    marks = config.data(*MESSAGES)["render"]
    if not isinstance(value, dict):
        return [pad + marks["bullet"] + str(value)]
    inner = pad + marks["indent"]
    first, *rest = _lines(value, inner) or [inner]
    return [pad + marks["bullet"] + first[len(inner) :], *rest]
