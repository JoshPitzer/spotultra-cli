import hashlib
import json
from pathlib import Path

from .. import config, datafiles
from ..errors import ProjectError
from . import storage

RAW_DIR = config.data(*datafiles.EXCHANGE_LAYOUT)["catalog_files"]["raw"]
MANIFEST_FILE = config.data(*datafiles.EXCHANGE_LAYOUT)["catalog_files"]["raw_manifest"]


class DuplicateContent(ProjectError):
    pass


def intake_lock(root: Path):
    return storage.lock(root / _files()["raw_intake_lock"])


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
    return _store(home, content, pattern, kind, source.name, str(source), elsewhere or {})


def add_documents(home: Path, paths: list[str], elsewhere: dict[str, Path] | None = None) -> dict:
    names, texts = config.data(*datafiles.EXCHANGE_LAYOUT)["raw_batch"], _texts()
    added, held = 0, []
    for source in _expand(paths):
        holder = _holder(home, hashlib.sha256(source.read_bytes()).hexdigest(), elsewhere or {})
        if holder:
            held.append(texts["held_by"].format(source=source, holder=holder))
            continue
        add_document(home, source, elsewhere)
        added += 1
    return {names["added"]: added, names["held"]: held, names["manifest"]: str(home / RAW_DIR / MANIFEST_FILE)}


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
        elsewhere or {},
    )


def add_inputs(home: Path, inputs: list[tuple[str, str]], elsewhere: dict[str, Path], *, allow_folders: bool = False) -> dict:
    if allow_folders and all(kind == "file" for kind, _ in inputs):
        paths = [value for _, value in inputs]
        if len(paths) != 1 or not Path(paths[0]).expanduser().is_file():
            return add_documents(home, paths, elsewhere)
    writers = {"file": add_document, "text": add_transcript}
    if len(inputs) == 1:
        kind, value = inputs[0]
        return writers[kind](home, value, elsewhere)
    names = config.data(*datafiles.EXCHANGE_LAYOUT)
    keys = names["raw_batch"]
    added, held, failed = [], [], []
    for position, (kind, value) in enumerate(inputs, 1):
        item = {keys["input"]: position, keys["option"]: kind}
        values = [value]
        if allow_folders and kind == "file":
            try:
                values = [str(path) for path in _expand([value])]
            except (ProjectError, OSError, ValueError) as error:
                failed.append({**item, keys["path"]: value, keys["detail"]: str(error)})
                continue
        for source in values:
            if kind == "file":
                item[keys["path"]] = source
            try:
                entry = writers[kind](home, source, elsewhere)
            except DuplicateContent as error:
                held.append({**item, keys["detail"]: str(error)})
            except (ProjectError, OSError, ValueError) as error:
                failed.append({**item, keys["detail"]: str(error)})
            else:
                added.append({**item, _keys()["sha256"]: entry[_keys()["sha256"]]})
    result = {keys["added"]: added, keys["held"]: held, keys["failed"]: failed, keys["manifest"]: str(home / RAW_DIR / MANIFEST_FILE)}
    if failed:
        result[names["result"]["stopped"]] = _texts()["batch_failed"].format(count=len(failed))
    return result


def _store(home: Path, content: bytes, pattern: str, kind: str, name: str, origin: str, elsewhere: dict[str, Path]) -> dict:
    sha = hashlib.sha256(content).hexdigest()
    data = manifest(home)
    keys, texts = _keys(), _texts()
    for entry in data[keys["documents"]]:
        if entry.get(keys["sha256"]) == sha:
            raise DuplicateContent(
                texts["held"].format(raw=RAW_DIR, name=entry.get(keys["name"]), kind=entry.get(keys["kind"]), added=entry.get(keys["added_utc"]), sha=sha)
            )
    for label, other in elsewhere.items():
        if other != home and present(other) and sha in hashes(other):
            raise DuplicateContent(texts["held_elsewhere"].format(sha=sha, label=label))
    file = _raw_file(home, pattern, sha)
    storage.atomic_write(home / file, content)
    entry = {keys["sha256"]: sha, keys["file"]: file, keys["kind"]: kind, keys["name"]: name, keys["added_utc"]: config.now(), keys["from"]: origin}
    data[keys["documents"]].append(entry)
    try:
        write_json(home / RAW_DIR / MANIFEST_FILE, data)
    except OSError:
        (home / file).unlink(missing_ok=True)
        raise
    return entry


def _raw_file(home: Path, pattern: str, sha: str) -> str:
    short = f"{RAW_DIR}/{pattern.format(sha=sha[: _files()['raw_hash_chars']])}"
    return short if not (home / short).exists() else f"{RAW_DIR}/{pattern.format(sha=sha)}"


def _expand(paths: list[str]) -> list[Path]:
    found: list[Path] = []
    for path in paths:
        source = Path(path).expanduser().resolve()
        if source.is_dir():
            files = sorted(p for p in source.rglob("*") if p.is_file() and not any(part.startswith(".") for part in p.relative_to(source).parts))
            if not files:
                raise ProjectError(_texts()["empty_folder"].format(source=source))
            found += [f for f in files if f not in found]
        elif source.is_file():
            found += [] if source in found else [source]
        else:
            raise ProjectError(_texts()["not_file"].format(source=source))
    return found


def _holder(home: Path, sha: str, elsewhere: dict[str, Path]) -> str | None:
    if sha in hashes(home):
        return _texts()["held_here"].format(raw=RAW_DIR)
    return next((label for label, other in elsewhere.items() if other != home and present(other) and sha in hashes(other)), None)


def read_json(path: Path) -> dict:
    try:
        data = json.loads(storage.read_shared(path))
    except (OSError, ValueError) as e:
        raise ProjectError(config.data(*datafiles.MESSAGES_COMMON)["files"]["unreadable"].format(path=path, error=e)) from None
    if not isinstance(data, dict):
        raise ProjectError(_texts()["not_object"].format(path=path))
    return data


def write_json(path: Path, data) -> None:
    storage.atomic_text(path, json.dumps(data, indent=config.data(*datafiles.EXCHANGE_LAYOUT)["output"]["json_indent"], ensure_ascii=False) + "\n")


def _keys() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["raw_manifest"]


def _files() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["catalog_files"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_CORE)["raw"]
