from string import Formatter

from . import names, paths

RENDER_ERRORS = (ValueError, KeyError, AttributeError, IndexError, TypeError)


def questions(source: dict, style: dict, run_settings: dict) -> tuple[dict, dict]:
    keys = names.keys()
    known = {**names.rules()["settings"], **run_settings}
    settings = {name: {keys["value"]: value} for name, value in known.items()}
    rendered, failed = {}, {}
    for question, own in style["questions"].items():
        bindings = {**settings, **style["placeholders"], **own}
        suffix = {keys["path"]: style["suffix"]} if "suffix" in style else None
        for path, present, template in paths.expand(source, question):
            if not present or not isinstance(template, str):
                continue
            gaps: list[str] = []
            try:
                text = fill(template, source, bindings, (), gaps)
                tail = resolve(suffix, source, bindings, (), gaps, keys["path"]) if suffix else ""
            except RENDER_ERRORS as e:
                gaps.append(names.messages()["render"].format(error=e))
            if gaps:
                failed[path] = gaps
            else:
                rendered[path] = text + tail
    return rendered, failed


def fill(template: str, source: dict, bindings: dict, seen: tuple, gaps: list[str]) -> str:
    values, before = {}, len(gaps)
    for _, field, _, _ in Formatter().parse(template):
        if field is not None:
            value = resolve(bindings.get(field), source, bindings, seen, gaps, field)
            if value is not None:
                values[field] = value
    return template if len(gaps) > before else template.format_map(values)


def resolve(binding, source: dict, bindings: dict, seen: tuple, gaps: list[str], field: str) -> str | None:
    keys, texts = names.keys(), names.messages()
    if not isinstance(binding, dict):
        gaps.append(texts["unbound"].format(field=field))
        return None
    if keys["value"] in binding:
        return str(binding[keys["value"]])
    for kind in (keys["identifier"], keys["literal"]):
        if kind in binding:
            return quote(str(binding[kind]), source.get(kind))
    path = binding.get(keys["path"])
    fragment = paths.lookup(source, path) if isinstance(path, str) and path not in seen else None
    if not isinstance(fragment, str):
        gaps.append(texts["unfilled"].format(field=field, path=path))
        return None
    return fill(fragment, source, {**bindings, **(binding.get(keys["with"]) or {})}, (*seen, path), gaps)


def quote(text: str, spec) -> str:
    keys = names.keys()
    if not isinstance(spec, dict) or not isinstance(spec.get(keys["template"]), str):
        return text
    for old, new in spec.get(keys["escape"]) or []:
        text = text.replace(old, new)
    return spec[keys["template"]].format_map({keys["text"]: text})


def uses_read(template: str) -> bool:
    try:
        return any(field == "read" for _, field, _, _ in Formatter().parse(template))
    except RENDER_ERRORS:
        return False
