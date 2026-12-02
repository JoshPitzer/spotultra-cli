from pathlib import Path

import yaml

from .... import config, datafiles, textfiles, yamltext
from ....core import library, specyaml
from ....core.discovery import documented
from ....core.model.parsing import member_spec
from ....core.project import PROJECT_FILE
from ....errors import ProjectError
from ....exchange import instructions, layout


def relationship_option(command):
    command.arg(instructions.option("relationship"), action="append", nargs=2, metavar=("PAIR", "SOURCE"))


def relationships(items):
    mappings = []
    parents = {}
    for expression, citation in items or []:
        errors = specyaml.Errors()
        rel = member_spec.parsed_relationship(expression, errors, None, None)
        errors.check()
        if not citation.strip() or not rel.active or rel.both_directions:
            raise ProjectError(instructions.text("relationship_form"))
        child, parent = (rel.from_table, rel.from_column), (rel.to_table, rel.to_column)
        key, target = (tuple(v.casefold() for v in end) for end in (child, parent))
        if parents.setdefault(key, target) != target:
            raise ProjectError(instructions.text("relationship_conflict", table=child[0], column=child[1], first=parents[key], second=parent))
        mapping = documented.Mapping(expression, citation.strip(), child, parent)
        if mapping not in mappings:
            mappings.append(mapping)
    return mappings


def params(items) -> dict[str, str]:
    values = {}
    for item in items or []:
        key, sep, value = item.partition(layout.names()["param_separator"])
        if not sep or not key.strip():
            raise ProjectError(config.data(*datafiles.MESSAGES_COMMON)["options"]["param_form"].format(item=item))
        values[key.strip()] = value
    return values


def source_file(path: str, values: dict) -> tuple[Path, dict]:
    file = Path(path).expanduser().resolve()
    try:
        text = textfiles.read(file)
        given, held = yamltext.load(text), yaml.load(text, Loader=yaml.BaseLoader)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ProjectError(instructions.text("source_file_unreadable", path=file, error=error)) from None
    key = library.spec_keys()[PROJECT_FILE]["params"]
    if not isinstance(given, dict) or not isinstance(given.get(key) or {}, dict):
        raise ProjectError(instructions.text("source_file_not_mapping", path=file))
    params = held[key] if isinstance(given.get(key), dict) else {}
    return file, {**given, key: {**params, **values}}
