import re
from pathlib import Path

from .... import config, datafiles
from ....core import connection, datasource, library, raw
from ....core import project as project_spec
from ....core.catalog import layout as catalog_layout
from ....core.catalog import mapping as catalog_mapping
from ....core.catalog import roots as catalog_roots
from ....core.project import PROJECT_FILE
from ....errors import ProjectError, SpotUltraError
from ....exchange import instructions, layout
from ...shared.session import inputs


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["init"]


def _keys() -> dict:
    return library.spec_keys()[PROJECT_FILE]


def names(root: Path, data_sources: list[str]) -> dict[str, str]:
    naming, named = layout.names()["source_naming"], layout.names()["data_source_record"]["name"]
    found: dict[str, str] = {}
    for ds in data_sources:
        given = datasource.record(root / catalog_layout.DATA_SOURCES_DIR / ds).get(named) or ds
        words = re.findall(naming["words"], str(given))
        name = "".join(w[:1].upper() + w[1:] for w in words) or naming["lead"]
        name = name if name[:1].isalpha() else naming["lead"] + name
        base, n = name, 2
        while name in found:
            name, n = naming["again"].format(name=base, n=n), n + 1
        found[name] = ds
    return found


def given(templates: list[str], files: list[str], params: list[str]) -> tuple[dict, dict]:
    pattern = library.spec_keys()["source"]["source_name"]
    qualifier, dot = layout.names()["source_qualifier"], layout.names()["param_qualifier"]
    chosen: dict = {}
    for kind, items in (("template", templates), ("file", files)):
        for item in items:
            head, sep, rest = item.partition(qualifier)
            name, value = (head, rest) if sep and rest and re.fullmatch(pattern, head) and not Path(item).expanduser().exists() else (None, item)
            if name in chosen:
                raise ProjectError(_texts()["source_twice"].format(name=name) if name else instructions.text("init_kind"))
            chosen[name] = (kind, value)
    values: dict = {}
    for key, value in inputs.params(params).items():
        head, sep, rest = key.partition(dot)
        name, key = (head, rest) if sep and rest and re.fullmatch(pattern, head) else (None, key)
        values.setdefault(name, {})[key] = value
    return chosen, values


def checked(chosen: dict, values: dict, known: list[str] | None) -> None:
    qualified = [n for n in [*chosen, *values] if n is not None]
    if known is None:
        if qualified and None in [*chosen, *values]:
            raise ProjectError(_texts()["source_unqualified"])
        return
    for name in qualified:
        if name not in known:
            raise ProjectError(_texts()["source_unknown"].format(given=name, name=name, names=config.listed(known)))


def derived(root: Path, name: str, data_source: str) -> tuple[dict, str | None]:
    usable = _usable(root, data_source)
    profiled = [(cid, profile) for cid in usable if (profile := _profile(root, cid))]
    shown = config.listed(usable) if usable else _texts()["no_connections"]
    if not profiled:
        raise ProjectError(_texts()["source_unprofiled"].format(data_source=_label(root, data_source), connections=shown, name=name))
    if len(profiled) > 1:
        raise ProjectError(_texts()["source_profiles"].format(data_source=_label(root, data_source), connections=shown, name=name))
    connection_id, profile = profiled[0]
    record, keys = layout.names()["connection_record"], _keys()
    if record["source"] in profile:
        return project_spec.given_source(profile[record["source"]]), connection_id
    return {keys["template"]: profile[record["template"]], keys["params"]: {k: str(v) for k, v in (profile.get(record["params"]) or {}).items()}}, connection_id


def reaching(root: Path, data_source: str) -> str | None:
    usable = _usable(root, data_source)
    profiled = [cid for cid in usable if _profile(root, cid)]
    return profiled[0] if len(profiled) == 1 else (usable[0] if len(usable) == 1 else None)


def entry(root: Path, connection_id: str) -> dict | None:
    stored = raw.read_json(connection.home(root, connection_id) / connection.RECORD_FILE)
    members, keys = layout.names()["members"], _keys()
    details = (stored.get(layout.names()["connection_record"]["connection"]) or {}).get(members["connection_details"]) or {}
    kind, path = details.get(members["details_type"]), details.get(members["details_path"])
    if not kind or not path:
        return None
    return {keys["connection_type"]: kind, keys["connection_path"]: path, keys["connection_guid"]: connection_id}


def _usable(root: Path, data_source: str) -> list[str]:
    try:
        return catalog_mapping.usable_connections(root, data_source, catalog_roots.tenant())
    except SpotUltraError:
        return []


def _profile(root: Path, connection_id: str) -> dict:
    record = connection.home(root, connection_id) / connection.RECORD_FILE
    return (raw.read_json(record).get(layout.names()["connection_record"]["profile"]) or {}) if record.is_file() else {}


def _label(root: Path, data_source: str) -> str:
    return datasource.record(root / catalog_layout.DATA_SOURCES_DIR / data_source).get(layout.names()["data_source_record"]["name"]) or data_source
