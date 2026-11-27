from string import Formatter

from . import names

RENDER_ERRORS = (ValueError, KeyError, AttributeError, IndexError, TypeError)


class _Open(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def questions(source: dict) -> tuple[dict, dict]:
    rules = names.rules()
    made_up = rules["made_up"]
    rendered, failed = {}, {}
    for question in made_up["questions"]:
        bindings = {**made_up["defaults"], **(question.get("with") or {})}
        for path, template in _matches(source, question["path"].split(rules["path_separator"]), ()):
            if not isinstance(template, str):
                continue
            try:
                rendered[path] = fill(template, source, bindings, ()) + (resolve(question.get("then"), source, bindings, ()) or "")
            except RENDER_ERRORS as e:
                failed[path] = str(e)
    return rendered, failed


def fill(template: str, source: dict, bindings: dict, seen: tuple) -> str:
    values = _Open()
    for _, field, _, _ in Formatter().parse(template):
        if field:
            value = _value(field, source, bindings, seen)
            if value is not None:
                values[field] = value
    return template.format_map(values)


def quote(text: str, spec) -> str:
    keys = names.keys()
    if not isinstance(spec, dict) or not isinstance(spec.get(keys["template"]), str):
        return text
    for old, new in spec.get(keys["escape"]) or []:
        text = text.replace(old, new)
    return spec[keys["template"]].format_map({keys["text"]: text})


def _matches(value, parts: list[str], done: tuple):
    rules = names.rules()
    if not parts:
        yield rules["path_separator"].join(done), value
        return
    if not isinstance(value, dict):
        return
    head, rest = parts[0], parts[1:]
    for key in value if head == rules["wildcard"] else [head] if head in value else []:
        yield from _matches(value[key], rest, (*done, key))


def _lookup(source: dict, path: str):
    value = source
    for part in path.split(names.rules()["path_separator"]):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _value(field: str, source: dict, bindings: dict, seen: tuple) -> str | None:
    return resolve(bindings.get(field), source, bindings, seen)


def resolve(binding, source: dict, bindings: dict, seen: tuple) -> str | None:
    if not isinstance(binding, dict):
        return None
    keys = names.keys()
    if "value" in binding:
        return str(binding["value"])
    for kind in (keys["identifier"], keys["literal"]):
        if kind in binding:
            return quote(str(binding[kind]), source.get(kind))
    path = binding.get("path")
    fragment = _lookup(source, path) if isinstance(path, str) else None
    if not isinstance(fragment, str) or path in seen:
        return None
    return fill(fragment, source, {**bindings, **(binding.get("with") or {})}, (*seen, path))
