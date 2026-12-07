import errno
import json
import os
import re
import shutil
import stat
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath

from .. import config, datafiles, textfiles
from ..errors import ProjectError

SHARING_ERRORS = (PermissionError,) if os.name == "nt" else ()


def filesystem_path(path: Path) -> Path:
    if os.name != "nt":
        return Path(path)
    value = os.path.abspath(path)
    if value.startswith("\\\\?\\"):
        return Path(value)
    return Path("\\\\?\\UNC\\" + value[2:] if value.startswith("\\\\") else "\\\\?\\" + value)


def child_path(parent: Path, name: str, suffix: str = "") -> Path:
    if (
        not isinstance(name, str)
        or not name.strip()
        or name in (".", "..")
        or "\x00" in name
        or PureWindowsPath(name).name != name
        or Path(name).name != name
        or (os.name == "nt" and _windows_reserved(name + suffix))
    ):
        raise ProjectError(_texts()["not_child"].format(name=name, parent=parent))
    return Path(parent) / (name + suffix)


def _windows_reserved(name: str) -> bool:
    rules = _windows_names()
    return (
        name.endswith(tuple(rules["trailing"]))
        or any(character in rules["forbidden"] or ord(character) < rules["control_below"] for character in name)
        or name.partition(".")[0].rstrip(rules["trailing"]).upper() in rules["devices"]
    )


def _directory_or_missing(path: Path) -> bool:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise ProjectError(_texts()["not_directory"].format(path=path))
    return path.is_dir()


def pending_directories(parent: Path) -> Iterator[Path]:
    pending = _files()["pending"]
    for path in parent.glob(f".*{pending}"):
        yield parent / path.name[1:].removesuffix(pending)


def _recover_directory(target: Path, backup: Path, journal: Path) -> None:
    exists = _directory_or_missing(target)
    pending = journal.exists()
    if journal.is_symlink() or (pending and (not journal.is_file() or journal.read_bytes() != os.fsencode(target.name))):
        raise ProjectError(_texts()["unrecognized"].format(journal=journal))
    if _directory_or_missing(backup):
        if not pending:
            raise ProjectError(_texts()["backup_held"].format(backup=backup))
        if exists:
            shutil.rmtree(backup)
        else:
            backup.replace(target)
    if pending:
        journal.unlink()


@contextmanager
def _directory_transaction(target: Path):
    parent = target.parent
    _directory_or_missing(parent)
    parent.mkdir(parents=True, exist_ok=True)
    files, lock_suffix = _files(), config.data(*datafiles.MESSAGES_COMMON)["files"]["lock_suffix"]
    backup = parent / f".{target.name}{files['previous']}"
    journal = parent / f".{target.name}{files['pending']}"
    with lock(parent / f".{target.name}{lock_suffix}"):
        _recover_directory(target, backup, journal)
        yield backup, journal


def recover_directory(target: Path) -> None:
    with _directory_transaction(target):
        pass


@contextmanager
def staged_directory(target: Path):
    target = Path(target)
    with _directory_transaction(target) as (backup, journal), tempfile.TemporaryDirectory(prefix=_files()["staging"], dir=target.parent) as directory:
        stage = Path(directory)
        yield stage
        if not _directory_or_missing(target):
            stage.replace(target)
            return
        shutil.copymode(target, stage)
        atomic_write(journal, os.fsencode(target.name))
        try:
            target.replace(backup)
            try:
                stage.replace(target)
            except BaseException:
                backup.replace(target)
                raise
            with suppress(OSError):
                shutil.rmtree(backup)
        finally:
            if not backup.exists():
                with suppress(OSError):
                    journal.unlink()


@contextmanager
def lock(path: Path, timeout: float | None = None):
    timeout = _limits()["lock_timeout"] if timeout is None else timeout
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    stream = _held(path, deadline)
    try:
        yield
    finally:
        _clear(path, stream)


def _clear(path: Path, stream) -> None:
    if os.name != "nt":
        _discard(path)
    _release(stream)
    stream.close()
    if os.name == "nt":
        _discard(path)


def _discard(path: Path) -> None:
    with suppress(OSError):
        path.unlink()


def _held(path: Path, deadline: float):
    while True:
        if path.is_symlink():
            raise ProjectError(_texts()["symlink"].format(path=path))
        files = _files()
        flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        stream = os.fdopen(os.open(path, flags, files["mode"]), files["lock_open"])
        try:
            while not _acquire(stream):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ProjectError(_texts()["busy"].format(path=path))
                time.sleep(min(_limits()["lock_poll"], remaining))
            if _current(stream, path):
                stream.seek(0, os.SEEK_END)
                if stream.tell() == 0:
                    stream.write(b"\0")
                    stream.flush()
                return stream
            _release(stream)
        except BaseException:
            stream.close()
            raise
        stream.close()


def _current(stream, path: Path) -> bool:
    try:
        held, named = os.fstat(stream.fileno()), os.stat(path)
    except OSError:
        return False
    return (held.st_dev, held.st_ino) == (named.st_dev, named.st_ino)


def _acquire(stream) -> bool:
    if os.name == "nt":
        import msvcrt

        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK} or getattr(error, "winerror", None) == 33:
                return False
            raise
    else:
        import fcntl

        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno in {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK}:
                return False
            raise
    return True


def _release(stream) -> None:
    if os.name == "nt":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def atomic_write(path: Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    files = _files()
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=files["temporary"], dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, files["write_open"]) as stream:
            if os.name != "nt" and path.exists():
                os.fchmod(stream.fileno(), stat.S_IMODE(path.stat().st_mode))
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        _shared(os.replace, temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def read_shared(path: Path) -> str:
    return _shared(textfiles.read, path)


def _shared(action, *args):
    limits = _limits()
    for _ in range(limits["sharing_attempts"] - 1):
        try:
            return action(*args)
        except SHARING_ERRORS:
            time.sleep(limits["sharing_delay"])
    return action(*args)


def atomic_text(path: Path, text: str) -> None:
    atomic_write(path, textfiles.encode(text))


def atomic_json(path: Path, data) -> None:
    atomic_text(path, json.dumps(data, indent=config.data(*datafiles.EXCHANGE_LAYOUT)["output"]["json_indent"]) + "\n")


class ItemFiles(dict):
    def add(self, path, data: bytes) -> None:
        key = path if isinstance(path, str) else PurePath(path).as_posix()
        if key in self:
            raise ProjectError(_texts()["item_duplicate"].format(path=key, manifest=_item()["manifest"]))
        self[key] = data


def write_item(target: Path, files: dict[str, bytes], item_type: str | None = None, name: str | None = None) -> Path:
    keys = _item()
    about = {keys["type"]: item_type, keys["name"]: name}
    for key, value in about.items():
        if not _about(value):
            raise ProjectError(_texts()["item_about"].format(value=value, key=key))
    listed = []
    with staged_directory(target) as stage:
        for number, path in enumerate(sorted(files), 1):
            if not _published(path):
                raise ProjectError(_texts()["item_path"].format(path=path, target=target))
            stored = _stored_name(number, path, keys)
            (stage / stored).write_bytes(files[path])
            listed.append({keys["path"]: path, keys["file"]: stored})
        manifest = {**{key: value for key, value in about.items() if value is not None}, keys["parts"]: listed}
        textfiles.write(stage / keys["manifest"], json.dumps(manifest, indent=config.data(*datafiles.EXCHANGE_LAYOUT)["output"]["json_indent"]) + "\n")
    return Path(target)


def item_listing(folder: Path) -> tuple[str | None, str | None, list[tuple[str, str]]]:
    keys, detail = _item(), _texts()["item_detail"]
    folder = Path(folder)
    try:
        manifest = json.loads(read_shared(folder / keys["manifest"]))
        if not isinstance(manifest, dict):
            raise ValueError(detail["not_object"])
        item_type, name = manifest.get(keys["type"]), manifest.get(keys["name"])
        if not (_about(item_type) and _about(name)):
            raise ValueError(detail["about"])
        listed = _parts(manifest.get(keys["parts"]), keys, detail)
    except (OSError, ValueError) as error:
        raise ProjectError(_texts()["item_unreadable"].format(folder=folder, manifest=keys["manifest"], error=error)) from None
    return item_type, name, listed


def _parts(entries, keys: dict, detail: dict) -> list[tuple[str, str]]:
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise ValueError(detail["parts"])
    listed = [(entry.get(keys["path"]), entry.get(keys["file"])) for entry in entries]
    if not all(isinstance(path, str) and isinstance(file, str) for path, file in listed):
        raise ValueError(detail["parts"])
    paths, stored = [path for path, _ in listed], [file for _, file in listed]
    if len(set(paths)) != len(paths) or len(set(stored)) != len(stored) or keys["manifest"] in stored:
        raise ValueError(detail["repeated"])
    if not all(_published(path) for path in paths):
        raise ValueError(detail["path"])
    return listed


def _about(value) -> bool:
    return value is None or (isinstance(value, str) and bool(value))


def read_item(folder: Path) -> tuple[str | None, str | None, dict[str, bytes]]:
    item_type, name, listed = item_listing(folder)
    files = {}
    for path, stored in listed:
        try:
            files[path] = child_path(folder, stored).read_bytes()
        except OSError as error:
            raise ProjectError(_texts()["item_unreadable"].format(folder=folder, manifest=_item()["manifest"], error=error)) from None
    return item_type, name, files


def _published(path) -> bool:
    if not isinstance(path, str) or not path or "\\" in path or "\x00" in path or PurePosixPath(path).is_absolute():
        return False
    return all(segment not in ("", ".", "..") for segment in path.split("/"))


def _stored_name(number: int, path: str, keys: dict) -> str:
    suffix = PurePosixPath(path).suffix
    return str(number).zfill(int(keys["digits"])) + (suffix if re.fullmatch(keys["suffix"], suffix) else "")


def _item() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["stored_item"]


def _files() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["storage_files"]


def _limits() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["core_limits"]


def _windows_names() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)["windows_names"]


def _texts() -> dict:
    return config.data(*datafiles.MESSAGES_CORE_CORE)["storage"]
