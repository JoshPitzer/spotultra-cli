import json
from pathlib import Path

from ... import config
from .. import storage
from . import layout


def remember(root: Path) -> Path:
    pointer = _pointer_path()
    with storage.lock(pointer.with_name(f".{pointer.name}.lock")):
        data = _pointer_data()
        legacy = (
            [{"catalog": data["catalog"], "remembered_utc": data.get("remembered_utc")}]
            if isinstance(data.get("catalog"), str) and not data.get(layout.KNOWN_KEY)
            else []
        )
        entries = [e for e in [*(data.get(layout.KNOWN_KEY) or []), *legacy] if isinstance(e, dict) and e.get("catalog") != str(root)]
        entries.insert(0, {"catalog": str(root), "remembered_utc": layout.now()})
        storage.atomic_json(pointer, {"catalog": str(root), layout.KNOWN_KEY: entries})
    return pointer


def known() -> tuple[list[Path], list[Path]]:
    data = _pointer_data()
    paths = [Path(e["catalog"]) for e in data.get(layout.KNOWN_KEY) or [] if isinstance(e, dict) and isinstance(e.get("catalog"), str)]
    current = data.get("catalog")
    if isinstance(current, str) and Path(current) not in paths:
        paths.insert(0, Path(current))
    present = [p for p in paths if (p / layout.SCAFFOLD_FILE).is_file()]
    return present, [p for p in paths if p not in present]


def _pointer_data() -> dict:
    try:
        data = json.loads(_pointer_path().read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _pointer_path() -> Path:
    return Path(config.get("auth", "home")).expanduser() / layout.POINTER_FILE
