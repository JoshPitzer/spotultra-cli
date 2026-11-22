from pathlib import Path

import yaml

from ... import config
from ...errors import ConfigError, ProjectError

FOLDER = "capabilities"
INDEX_FILE = "index.yaml"
TOP_KEY = "categories"
LEVEL_KEY = "subcategories"
LEAF_KEYS = ("ask", "run", "more", "related")
COMMAND = "spotultra capabilities"
MESSAGES = ("messages", "setup.yaml")


def home() -> Path:
    return config.data_root() / FOLDER


def _read(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"{path}: cannot read the capabilities: {e}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: expected a mapping")
    return data


def _index(folder: Path, key: str) -> tuple[dict, dict]:
    data = _read(folder / INDEX_FILE)
    entries = data.get(key)
    if not isinstance(entries, dict) or not entries:
        raise ConfigError(f"{folder / INDEX_FILE}: expected a {key} mapping")
    return data, entries


def _listing(entries: dict) -> list[dict]:
    return [{"name": name, **{key: entry[key] for key in ("title", "does") if key in entry}} for name, entry in entries.items()]


def names() -> list[str]:
    return list(_index(home(), TOP_KEY)[1])


def run(path: list[str] | None = None) -> dict:
    words = [word for part in path or [] for word in part.split()]
    folder = home()
    top, entries = _index(folder, TOP_KEY)
    if not words:
        return {"spotultra": top["intro"], TOP_KEY: _listing(entries), "start": top["start"], "next": top["next"]["top"]}
    level, entry, walked = top, {}, []
    for position, word in enumerate(words):
        here = " ".join([COMMAND, *walked])
        if word not in entries:
            listed = config.listed(entries)
            raise ProjectError(config.data(*MESSAGES)["capabilities"]["unknown_word"].format(word=word, here=here, entries=listed))
        entry = entries[word]
        walked.append(word)
        if (folder / word / INDEX_FILE).is_file():
            folder = folder / word
            level, entries = _index(folder, LEVEL_KEY)
            continue
        if position < len(words) - 1:
            raise ProjectError(f"`{here} {word}` is the last level; nothing follows it")
        leaf = _read(folder / f"{word}.yaml")
        return {"capability": " ".join(walked), "does": entry["does"], **{key: leaf[key] for key in LEAF_KEYS if key in leaf}}
    return {
        "capability": " ".join(walked),
        **{key: entry[key] for key in ("title", "does") if key in entry},
        **({"about": level["about"]} if level.get("about") else {}),
        LEVEL_KEY: _listing(entries),
        "next": top["next"]["level"].format(path=" ".join(walked)),
    }


def register(command) -> None:
    c = command("capabilities", project=False)
    c.arg("path", nargs="*")


def invoke(args):
    return run(args.path)
