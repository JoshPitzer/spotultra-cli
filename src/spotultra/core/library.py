import re
from functools import cache

import yaml

from ..config import data, data_root, listed
from ..errors import ConfigError, ProjectError

MESSAGES_PATH = ("messages", "core", "core.yaml")


def _read(relative: str):
    path = data_root() / "library" / relative
    if not path.exists():
        raise ConfigError(f"library file not found: {path}")
    return yaml.safe_load(path.read_text())


def exchange_names() -> dict:
    return data("exchange", "layout.yaml")


def spec_keys() -> dict:
    return data("project", "spec-keys.yaml")


def exchange_texts() -> dict:
    return data("exchange", "instructions.yaml")


def refusal(name: str, /, **values) -> str:
    return str(exchange_texts()["refusals"][name]).format(**values)


@cache
def sources() -> dict[str, dict]:
    folder = data_root() / "library" / "sources"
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
        raise ConfigError(_texts()["unknown_template"].format(name=template_name, templates=listed(sources())))
    declared = template.get("connection") or {}
    shape, params = declared.get("path"), declared.get("params")
    if not shape or not params:
        raise ConfigError(_texts()["no_path_shape"].format(name=template_name, parameters=listed(template.get("parameters") or {})))
    forms = exchange_names()["connection_path"]
    names = re.findall(forms["placeholder"], shape)
    pattern = "".join(
        re.escape(part) if i % 2 == 0 else (forms["last"] if part == names[-1] else forms["other"]).format(name=part)
        for i, part in enumerate(re.split(forms["placeholder"], shape))
    )
    match = re.fullmatch(pattern, path or "")
    if not match:
        raise ConfigError(_texts()["path_shape"].format(path=path, shape=shape, name=template_name))
    return {name: str(value).format_map(match.groupdict()) for name, value in params.items()}


@cache
def probe() -> dict:
    return _read("probe.yaml")


def template_for(connection_type: str | None) -> dict | None:
    wanted = (connection_type or "").lower()
    return next((t for t in sources().values() if ((t.get("connection") or {}).get("type") or "").lower() == wanted), None)


def _texts() -> dict:
    return data(*MESSAGES_PATH)["library"]
