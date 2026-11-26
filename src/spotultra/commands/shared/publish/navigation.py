import json

from .... import config, datafiles
from ....core import library, mcode
from ....core.discovery import models
from ....core.project import DISCOVERY_DIR, PROJECT_FILE, Project, expression_name, fill, resolve_sources
from ....errors import ProjectError
from ....exchange import layout


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_SHARED)["publish"]


def model_source(project: Project) -> dict | None:
    if not project.source:
        return None
    try:
        resolved = resolve_sources(project)
    except ProjectError as e:
        return {"error": str(e)}
    profiled = _profile_rows(project)
    first = next(iter(resolved))
    template_key, laid = library.spec_keys()[PROJECT_FILE]["template"], layout.names()["profile_source"]["laid_over"]
    given = project.sources or {None: project.source}
    navigators = {
        name: _navigator(found[library.spec_keys()["source"]["table_m"]].strip(), profiled.get(name, ({}, {}, {})), given[name].get(template_key, laid))
        for name, found in resolved.items()
    }

    def pick(source: str | None):
        if source is not None and source not in navigators:
            raise ProjectError(
                _texts()["source_unknown"].format(name=source, names=config.listed(n for n in navigators if n is not None) or _texts()["no_sources"])
            )
        return navigators[first if source is None else source]

    def navigate(reference, kinds: dict | None = None, source: str | None = None) -> str:
        return pick(source)[0](reference, kinds)

    def unlisted(reference, origins: list[str], source: str | None = None) -> list[str] | None:
        return pick(source)[1](reference, origins)

    expressions = {k: v for found in resolved.values() for k, v in found["expressions"].items()}
    groups = {expression_name(None if name == first else name): list(found["expressions"]) for name, found in resolved.items()}
    return {"expressions": expressions, "groups": groups, "names": list(resolved), "navigate": navigate, "unlisted": unlisted}


def _navigator(table_m: str, profiled: tuple, template: str):
    rows, kinds_of, columns_of = profiled
    names, source_keys, name = layout.names(), library.spec_keys()["source"], models.COLUMNS["name"]
    item = source_keys["item"]
    needed = set(mcode.PLACEHOLDER.findall(table_m)) - {name}

    def navigate(reference, kinds: dict | None = None) -> str:
        if isinstance(reference, dict):
            given = {**({item: reference[name]} if name in reference else {}), **reference}
            return fill(table_m, given, _kinds(given, rows, kinds_of) if kinds is None else _item_kind(kinds, reference))
        values = {name: reference}
        if needed:
            row = rows.get(reference)
            if row is None:
                texts = _texts()
                mapping = layout.texts()["joins"]["list"].join(texts["mapping_entry"].format(key=k) for k in sorted(needed | {name}))
                profile = names["work_files"]["profile_json"]
                shown = {"reference": reference, "template": template, "needed": sorted(needed), "profile": profile, "mapping": mapping}
                raise ProjectError(texts["navigate_needs"].format(**shown))
            values = {item: reference, **{k: "" if v is None else v for k, v in row.items()}, **values}
        return fill(table_m, values, _item_kind(kinds_of.get(reference) or {}, rows.get(reference) or {}))

    def unlisted(reference, origins: list[str]) -> list[str] | None:
        table = reference.get(name) if isinstance(reference, dict) else reference
        if table is None or not any(columns_of.values()):
            return []
        if table not in columns_of:
            return None
        return [o for o in origins if o not in columns_of[table]] if columns_of[table] else []

    return navigate, unlisted


def _item_kind(kinds: dict, row: dict) -> dict:
    name, item = models.COLUMNS["name"], library.spec_keys()["source"]["item"]
    return {**({item: kinds[name]} if name in kinds and item not in row else {}), **kinds}


def _kinds(given: dict, rows: dict, kinds_of: dict) -> dict:
    name = models.COLUMNS["name"]
    row, kinds = rows.get(given.get(name)) or {}, kinds_of.get(given.get(name)) or {}
    return _item_kind({k: kind for k, kind in kinds.items() if k in row and str(row[k]) == str(given.get(k))}, given)


def _profile_rows(project: Project) -> dict[str | None, tuple[dict[str, dict], dict[str, dict], dict[str, list[str]]]]:
    path = project.work / DISCOVERY_DIR / layout.names()["work_files"]["profile_json"]
    if not path.exists():
        return {}
    keys = layout.names()["profile_record"]
    try:
        saved = json.loads(path.read_text())
    except ValueError:
        return {}
    if keys["sources"] in saved:
        return {name: _rows(summary, keys) for name, summary in (saved[keys["sources"]] or {}).items()}
    return {None: _rows(saved, keys), **({next(iter(project.sources)): _rows(saved, keys)} if project.sources else {})}


def _rows(saved: dict, keys: dict) -> tuple[dict[str, dict], dict[str, dict], dict[str, list[str]]]:
    tables = saved.get(keys["tables"]) or []
    held = {t[keys["name"]]: t.get(keys["source"]) or {models.COLUMNS["name"]: t[keys["name"]]} for t in tables}
    kinds_of = {t[keys["name"]]: t.get(keys["source_kinds"]) or {} for t in tables}
    unread = {u[keys["name"]]: [] for u in saved.get(keys["unreadable"]) or []}
    return held, kinds_of, {**unread, **{t[keys["name"]]: [c[keys["name"]] for c in t.get(keys["columns"]) or []] for t in tables}}
