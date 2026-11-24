from pathlib import Path

import yaml

from .... import config, datafiles
from ....core import library
from ....core.project import PROJECT_FILE
from ....errors import ProjectError
from ....exchange import instructions, layout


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
        text = file.read_text()
        given, held = yaml.safe_load(text), yaml.load(text, Loader=yaml.BaseLoader)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ProjectError(instructions.text("source_file_unreadable", path=file, error=error)) from None
    key = library.spec_keys()[PROJECT_FILE]["params"]
    if not isinstance(given, dict) or not isinstance(given.get(key) or {}, dict):
        raise ProjectError(instructions.text("source_file_not_mapping", path=file))
    params = held[key] if isinstance(given.get(key), dict) else {}
    return file, {**given, key: {**params, **values}}
