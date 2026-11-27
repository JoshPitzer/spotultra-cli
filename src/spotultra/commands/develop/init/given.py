import re
from pathlib import Path

from .... import config, datafiles
from ....core import library
from ....core import project as project_spec
from ....core.project import PROJECT_FILE
from ....errors import ProjectError
from ....exchange import instructions, layout
from ...shared.session import inputs


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_DEVELOP)["init"]


def chosen(templates: list[str], files: list[str], params: list[str]) -> tuple[dict, dict]:
    pattern = library.spec_keys()["source"]["source_name"]
    qualifier, dot = layout.names()["source_qualifier"], layout.names()["param_qualifier"]
    found: dict = {}
    for build, items in ((templated, templates), (from_file, files)):
        for item in items:
            head, sep, rest = item.partition(qualifier)
            name, value = (head, rest) if sep and rest and re.fullmatch(pattern, head) and not Path(item).expanduser().exists() else (None, item)
            if name in found:
                raise ProjectError(_texts()["source_twice"].format(name=name) if name else instructions.text("init_kind"))
            found[name] = (build, value)
    values: dict = {}
    for key, value in inputs.params(params).items():
        head, sep, rest = key.partition(dot)
        name, key = (head, rest) if sep and rest and re.fullmatch(pattern, head) else (None, key)
        values.setdefault(name, {})[key] = value
    return found, values


def built(given: tuple, values: dict) -> dict:
    build, value = given
    return build(value, values)


def templated(template: str, values: dict) -> dict:
    templates = library.sources()
    if template not in templates:
        raise ProjectError(instructions.text("unknown_template", template=template, available=config.listed(templates)))
    source_keys = config.data(*datafiles.PROJECT_SPEC_KEYS)["source"]
    declared = templates[template].get(source_keys["parameters"]) or {}
    unknown = sorted(set(values) - set(declared))
    if unknown:
        listed = config.listed(declared) or instructions.text("no_parameters")
        raise ProjectError(instructions.text("template_unknown_params", template=template, unknown=config.listed(unknown), declared=listed))
    missing = [k for k, v in declared.items() if k not in values and not (isinstance(v, dict) and source_keys["parameter_default"] in v)]
    if missing:
        about = config.listed(instructions.text("template_param_about", name=k, about=(declared[k] or {}).get("about", "")) for k in missing)
        raise ProjectError(instructions.text("template_missing_params", template=template, about=about))
    keys = config.data(*datafiles.PROJECT_SPEC_KEYS)[PROJECT_FILE]
    return {keys["template"]: template, keys["params"]: values}


def from_file(path: str, values: dict) -> dict:
    file, given = inputs.source_file(path, values)
    source = project_spec.given_source(given)
    project_spec.resolve_source(project_spec.Project(file.parent, file.stem, "", source), templates=library.sources())
    return source


def over(source: dict, values: dict) -> dict:
    keys = config.data(*datafiles.PROJECT_SPEC_KEYS)[PROJECT_FILE]
    merged = {**source, keys["params"]: {**(source.get(keys["params"]) or {}), **values}}
    if merged.get(keys["template"]) in library.sources():
        return templated(merged[keys["template"]], merged[keys["params"]])
    project_spec.resolve(merged, templates=library.sources())
    return merged
