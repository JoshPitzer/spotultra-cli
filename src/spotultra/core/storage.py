import errno
import json
import os
import stat
import tempfile
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from ..errors import ProjectError


@contextmanager
def lock(path: Path, timeout: float = 120.0):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    stream = _held(path, deadline)
    try:
        yield
    finally:
        with suppress(OSError):
            path.unlink()
        _release(stream)
        stream.close()


def _held(path: Path, deadline: float):
    while True:
        stream = path.open("a+b")
        try:
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"\0")
                stream.flush()
            while not _acquire(stream):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ProjectError(f"{path}: another SpotUltra process is still using this transaction; retry when it finishes")
                time.sleep(min(0.05, remaining))
            if _current(stream, path):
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
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            if os.name != "nt" and path.exists():
                os.fchmod(stream.fileno(), stat.S_IMODE(path.stat().st_mode))
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def atomic_text(path: Path, text: str) -> None:
    atomic_write(path, text.encode("utf-8"))


def atomic_json(path: Path, data) -> None:
    atomic_text(path, json.dumps(data, indent=1) + "\n")
