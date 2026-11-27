from . import names


def join(parts) -> str:
    return names.rules()["path_separator"].join(parts)


def expand(data, path: str):
    yield from _expand(data, path.split(names.rules()["path_separator"]), ())


def lookup(data, path: str):
    for _, present, value in expand(data, path):
        return value if present else None
    return None


def _expand(value, parts: list[str], done: tuple):
    if not parts:
        yield join(done), True, value
        return
    head, rest = parts[0], parts[1:]
    if head == names.rules()["wildcard"]:
        for key in value if isinstance(value, dict) else ():
            yield from _expand(value[key], rest, (*done, key))
    elif isinstance(value, dict) and head in value:
        yield from _expand(value[head], rest, (*done, head))
    else:
        yield join((*done, *parts)), False, None
