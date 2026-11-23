from pathlib import Path

import yaml

from ... import config
from ...errors import ConfigError, ProjectError
from ...exchange import layout

FOLDER = "capabilities"
INDEX_FILE = "index.yaml"
TOP_KEY = "categories"
LEVEL_KEY = "subcategories"
LEAF_KEYS = ("ask", "run", "more", "related")
MESSAGES = ("messages", "setup.yaml")
COMMON = ("messages", "common.yaml")


def home() -> Path:
    return config.data_root() / FOLDER


def _texts() -> dict:
    return config.data(*MESSAGES)["capabilities"]


def _read(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(_texts()["unreadable"].format(path=path, error=e)) from None
    if not isinstance(data, dict):
        raise ConfigError(config.data(*COMMON)["files"]["not_mapping"].format(path=path))
    return data


def _index(folder: Path, key: str) -> tuple[dict, dict]:
    data = _read(folder / INDEX_FILE)
    entries = data.get(key)
    if not isinstance(entries, dict) or not entries:
        raise ConfigError(_texts()["no_entries"].format(path=folder / INDEX_FILE, key=key))
    return data, entries


def _listing(entries: dict) -> list[dict]:
    return [{layout.names()["result"]["name"]: name, **{key: entry[key] for key in ("title", "does") if key in entry}} for name, entry in entries.items()]


def names() -> list[str]:
    return list(_index(home(), TOP_KEY)[1])


def run(path: list[str] | None = None) -> dict:
    words = [word for part in path or [] for word in part.split()]
    folder = home()
    top, entries = _index(folder, TOP_KEY)
    shown = layout.names()["result"]
    if not words:
        return {shown["spotultra"]: top["intro"], TOP_KEY: _listing(entries), shown["start"]: top["start"], shown["next"]: top["next"]["top"]}
    texts = _texts()
    joined = texts["path_separator"]
    level, entry, walked = top, {}, []
    for position, word in enumerate(words):
        here = joined.join([texts["command"], *walked])
        if word not in entries:
            listed = config.listed(entries)
            raise ProjectError(texts["unknown_word"].format(word=word, here=here, entries=listed))
        entry = entries[word]
        walked.append(word)
        if (folder / word / INDEX_FILE).is_file():
            folder = folder / word
            level, entries = _index(folder, LEVEL_KEY)
            continue
        if position < len(words) - 1:
            raise ProjectError(texts["last_level"].format(here=here, word=word))
        leaf = _read(folder / f"{word}.yaml")
        return {shown["capability"]: joined.join(walked), shown["does"]: entry["does"], **{key: leaf[key] for key in LEAF_KEYS if key in leaf}}
    return {
        shown["capability"]: joined.join(walked),
        **{key: entry[key] for key in ("title", "does") if key in entry},
        **({shown["about"]: level["about"]} if level.get("about") else {}),
        LEVEL_KEY: _listing(entries),
        shown["next"]: top["next"]["level"].format(path=joined.join(walked)),
    }


def register(command) -> None:
    c = command("capabilities", project=False)
    c.arg(layout.names()["arguments"]["path"], nargs="*")


def invoke(args):
    return run(getattr(args, layout.names()["arguments"]["path"]))
