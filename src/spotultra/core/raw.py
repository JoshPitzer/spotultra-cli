import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from ..errors import ProjectError

RAW_DIR = "raw"
MANIFEST_FILE = "manifest.json"
TRANSCRIPT_SUFFIX = ".transcript.md"


def create(home: Path) -> None:
    (home / RAW_DIR).mkdir(parents=True)
    write_json(home / RAW_DIR / MANIFEST_FILE, {"documents": []})


def present(home: Path) -> bool:
    return (home / RAW_DIR / MANIFEST_FILE).is_file()


def manifest(home: Path) -> dict:
    data = read_json(home / RAW_DIR / MANIFEST_FILE)
    if not isinstance(data.get("documents"), list):
        raise ProjectError(f"{home / RAW_DIR / MANIFEST_FILE}: expected a documents list")
    return data


def hashes(home: Path) -> set[str]:
    return {entry["sha256"] for entry in manifest(home)["documents"] if isinstance(entry.get("sha256"), str)}


def add_document(home: Path, path: str | Path, elsewhere: dict[str, Path] | None = None) -> dict:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise ProjectError(f"{source} is not a file")
    content = source.read_bytes()
    extension = source.suffix.lower().lstrip(".") or "bin"
    return _store(home, content, f"{{sha}}.{extension}", "document", source.name, str(source), lambda target: shutil.copyfile(source, target), elsewhere or {})


def add_transcript(home: Path, text: str, elsewhere: dict[str, Path] | None = None) -> dict:
    if not text.strip():
        raise ProjectError("the transcript is empty; nothing stored")
    content = text.encode()
    return _store(
        home, content, "{sha}" + TRANSCRIPT_SUFFIX, "transcript", "transcript", "conversation", lambda target: target.write_bytes(content), elsewhere or {}
    )


def _store(home: Path, content: bytes, pattern: str, kind: str, name: str, origin: str, write, elsewhere: dict[str, Path]) -> dict:
    sha = hashlib.sha256(content).hexdigest()
    data = manifest(home)
    for entry in data["documents"]:
        if entry.get("sha256") == sha:
            raise ProjectError(
                f"already in {RAW_DIR}/ as {entry.get('name')} ({entry.get('kind')}, added {entry.get('added_utc')}): "
                f"identical content, sha256 {sha[:12]}…; nothing stored"
            )
    for label, other in elsewhere.items():
        if other != home and present(other) and sha in hashes(other):
            raise ProjectError(
                f"identical content (sha256 {sha[:12]}…) is already held by {label}; "
                "a document is stored once, under the data source or requirement it belongs to; nothing stored"
            )
    file = f"{RAW_DIR}/{pattern.format(sha=sha)}"
    write(home / file)
    entry = {"sha256": sha, "file": file, "kind": kind, "name": name, "added_utc": now(), "from": origin}
    data["documents"].append(entry)
    write_json(home / RAW_DIR / MANIFEST_FILE, data)
    return entry


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ProjectError(f"{path}: unreadable: {e}") from None
    if not isinstance(data, dict):
        raise ProjectError(f"{path}: expected a JSON object")
    return data


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
