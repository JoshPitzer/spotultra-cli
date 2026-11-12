import json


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
        return [pad + "- " + (", ".join(f"{k}={v}" for k, v in x.items()) if isinstance(x, dict) else str(x)) for x in value]
    out = []
    for k, v in value.items():
        if isinstance(v, (dict, list)) and v:
            out += [f"{pad}{k}:", *_lines(v, pad + "  ", k == "stages")]
        else:
            out.append(f"{pad}{k}: {v:.1f}" if seconds and isinstance(v, float) else f"{pad}{k}: {v}")
    return out
