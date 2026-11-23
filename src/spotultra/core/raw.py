import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .. import config
from ..errors import ProjectError

LAYOUT_PATH = ("exchange", "layout.yaml")
MESSAGES_PATH = ("messages", "core", "core.yaml")
CATALOG_MESSAGES_PATH = ("messages", "core", "catalog.yaml")
RAW_DIR = config.data(*LAYOUT_PATH)["catalog_files"]["raw"]
MANIFEST_FILE = config.data(*LAYOUT_PATH)["catalog_files"]["raw_manifest"]


def create(home: Path) -> None:
    (home / RAW_DIR).mkdir(parents=True)
    write_json(home / RAW_DIR / MANIFEST_FILE, {_keys()["documents"]: []})


def present(home: Path) -> bool:
    return (home / RAW_DIR / MANIFEST_FILE).is_file()


def manifest(home: Path) -> dict:
    data = read_json(home / RAW_DIR / MANIFEST_FILE)
    if not isinstance(data.get(_keys()["documents"]), list):
        raise ProjectError(_texts()["no_documents"].format(path=home / RAW_DIR / MANIFEST_FILE))
    return data


def hashes(home: Path) -> set[str]:
    keys = _keys()
    return {entry[keys["sha256"]] for entry in manifest(home)[keys["documents"]] if isinstance(entry.get(keys["sha256"]), str)}


def add_document(home: Path, path: str | Path, elsewhere: dict[str, Path] | None = None) -> dict:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise ProjectError(_texts()["not_file"].format(source=source))
    content = source.read_bytes()
    files = _files()
    extension = source.suffix.lower().lstrip(".") or files["raw_extension"]
    pattern = files["raw_document"].format(extension=extension)
    kind = _keys()["kinds"]["document"]
    return _store(home, content, pattern, kind, source.name, str(source), lambda target: shutil.copyfile(source, target), elsewhere or {})


def add_transcript(home: Path, text: str, elsewhere: dict[str, Path] | None = None) -> dict:
    if not text.strip():
        raise ProjectError(_texts()["empty_transcript"])
    content = text.encode()
    keys = _keys()
    return _store(
        home,
        content,
        _files()["raw_transcript"],
        keys["kinds"]["transcript"],
        keys["transcript_name"],
        keys["transcript_from"],
        lambda target: target.write_bytes(content),
        elsewhere or {},
    )


def _store(home: Path, content: bytes, pattern: str, kind: str, name: str, origin: str, write, elsewhere: dict[str, Path]) -> dict:
    sha = hashlib.sha256(content).hexdigest()
    data = manifest(home)
    keys, texts = _keys(), _texts()
    for entry in data[keys["documents"]]:
        if entry.get(keys["sha256"]) == sha:
            raise ProjectError(
                texts["held"].format(raw=RAW_DIR, name=entry.get(keys["name"]), kind=entry.get(keys["kind"]), added=entry.get(keys["added_utc"]), sha=sha)
            )
    for label, other in elsewhere.items():
        if other != home and present(other) and sha in hashes(other):
            raise ProjectError(texts["held_elsewhere"].format(sha=sha, label=label))
    file = f"{RAW_DIR}/{pattern.format(sha=sha)}"
    write(home / file)
    entry = {keys["sha256"]: sha, keys["file"]: file, keys["kind"]: kind, keys["name"]: name, keys["added_utc"]: now(), keys["from"]: origin}
    data[keys["documents"]].append(entry)
    write_json(home / RAW_DIR / MANIFEST_FILE, data)
    return entry


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(config.data(*CATALOG_MESSAGES_PATH)["mapping"]["unreadable"].format(path=path, error=e)) from None
    if not isinstance(data, dict):
        raise ProjectError(_texts()["not_object"].format(path=path))
    return data


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=config.data(*LAYOUT_PATH)["output"]["json_indent"], ensure_ascii=False) + "\n")


def now() -> str:
    times = config.data(*LAYOUT_PATH)["time_format"]
    return datetime.now(timezone.utc).isoformat(timespec=times["record_timespec"]).replace(times["utc_offset"], times["utc_suffix"])


def _keys() -> dict:
    return config.data(*LAYOUT_PATH)["raw_manifest"]


def _files() -> dict:
    return config.data(*LAYOUT_PATH)["catalog_files"]


def _texts() -> dict:
    return config.data(*MESSAGES_PATH)["raw"]
