import re
from functools import cache

import yaml

from .. import datafiles
from ..config import data, data_root, listed
from ..errors import ConfigError, ProjectError


def _read(parts: tuple[str, ...]):
    path = data_root().joinpath(*parts)
    if not path.exists():
        raise ConfigError(data(*datafiles.MESSAGES_COMMON)["files"]["not_found"].format(path=path))
    return yaml.safe_load(path.read_text())


def exchange_names() -> dict:
    return data(*datafiles.EXCHANGE_LAYOUT)


def profile_link(child: tuple[str, str], parent: tuple[str, str]) -> dict:
    keys = exchange_names()["profile_record"]
    member = data(*datafiles.LANGUAGES_DAX)["references"]["member"]
    ends = {keys["from"]: child, keys["to"]: parent}
    link = {side: member.format(table=table, column=column) for side, (table, column) in ends.items()}
    delimiters = data(*datafiles.DISCOVERY_PROFILE)["patterns"]["member_delimiters"]
    if any(re.search(delimiters, value) for pair in ends.values() for value in pair):
        link[keys["endpoints"]] = {side: list(pair) for side, pair in ends.items()}
    return link


def spec_keys() -> dict:
    return data(*datafiles.PROJECT_SPEC_KEYS)


def exchange_texts() -> dict:
    return data(*datafiles.EXCHANGE_INSTRUCTIONS)


def refusal(name: str, /, **values) -> str:
    return str(exchange_texts()["refusals"][name]).format(**values)


@cache
def sources() -> dict[str, dict]:
    folder = data_root().joinpath(*datafiles.LIBRARY_SOURCES_FOLDER)
    return {f.stem: yaml.safe_load(f.read_text()) for f in sorted(folder.glob("*.yaml"))}


def source_text(name: str) -> str:
    template = sources().get(name)
    if template is None:
        raise ProjectError(_texts()["unknown_source"].format(name=name))
    return yaml.safe_dump(template, sort_keys=False, width=exchange_names()["output"]["yaml_width"])


def templates_for(connection_type: str | None) -> dict[str, list[str]]:
    wanted = (connection_type or "").lower()
    return {
        name: list(t.get("parameters") or {}) for name, t in sources().items() if wanted and ((t.get("connection") or {}).get("type") or "").lower() == wanted
    }


def connection_params(template_name: str, path: str) -> dict[str, str]:
    template = sources().get(template_name)
    if template is None:
        raise ConfigError(refusal("unknown_template", template=template_name, available=listed(sources())))
    declared = template.get("connection") or {}
    shape, params = declared.get("path"), declared.get("params")
    if not shape or not params:
        raise ConfigError(_texts()["no_path_shape"].format(name=template_name, parameters=listed(template.get("parameters") or {})))
    found = path_values(shape, path)
    if found is None:
        raise ConfigError(_texts()["path_shape"].format(path=path, shape=shape, name=template_name))
    return {name: str(value).format_map(found) for name, value in params.items()}


def path_values(shape: str, path: str) -> dict[str, str] | None:
    forms = exchange_names()["connection_path"]
    names = re.findall(forms["placeholder"], shape)
    pattern = "".join(
        re.escape(part) if i % 2 == 0 else (forms["last"] if part == names[-1] else forms["other"]).format(name=part)
        for i, part in enumerate(re.split(forms["placeholder"], shape))
    )
    match = re.fullmatch(pattern, path or "")
    return match.groupdict() if match else None


@cache
def probe() -> dict:
    return _read(datafiles.LIBRARY_PROBE)


def template_for(connection_type: str | None) -> dict | None:
    wanted = (connection_type or "").lower()
    return next((t for t in sources().values() if ((t.get("connection") or {}).get("type") or "").lower() == wanted), None)


def _texts() -> dict:
    return data(*datafiles.MESSAGES_CORE_CORE)["library"]
