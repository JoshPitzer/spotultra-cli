from .... import config, datafiles
from ....errors import ProjectError
from . import given, profiles


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["init"]


def resolved(templates: list[str], files: list[str], params: list[str], link: dict | None) -> tuple[dict, list[dict], bool]:
    chosen, values = given.chosen(templates, files, params)
    if not link:
        return _unlinked(chosen, values)
    root = link["root"]
    named = profiles.names(root, link["data_sources"])
    _known(chosen, values, list(named))
    _first(chosen, values, next(iter(named)))
    sources, connections = {}, []
    for name, data_source in named.items():
        if name in chosen:
            sources[name], reached = given.built(chosen[name], values.get(name) or {}), profiles.reaching(root, data_source)
        else:
            found, reached = profiles.derived(root, name, data_source)
            sources[name] = given.over(found, values.get(name) or {})
        held = profiles.entry(root, reached) if reached else None
        if held:
            connections.append(held)
    return sources, connections, len(named) > 1


def _unlinked(chosen: dict, values: dict) -> tuple[dict, list[dict], bool]:
    qualified = any(name is not None for name in chosen)
    if qualified and (None in chosen or None in values):
        raise ProjectError(_texts()["source_unqualified"])
    for name in values:
        if name not in chosen:
            raise ProjectError(_texts()["param_source_unknown"].format(name=name, names=config.listed(n for n in chosen if n) or _texts()["no_named_sources"]))
    return {name: given.built(found, values.get(name) or {}) for name, found in chosen.items()}, [], qualified


def _known(chosen: dict, values: dict, known: list[str]) -> None:
    for name in (n for n in [*chosen, *values] if n is not None):
        if name not in known:
            raise ProjectError(_texts()["source_unknown"].format(given=name, name=name, names=config.listed(known)))


def _first(chosen: dict, values: dict, first: str) -> None:
    if None in chosen and first in chosen:
        raise ProjectError(_texts()["source_twice"].format(name=first))
    if None in chosen:
        chosen[first] = chosen.pop(None)
    if None in values:
        values[first] = {**values.pop(None), **values.get(first, {})}
