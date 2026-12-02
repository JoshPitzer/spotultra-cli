import json
import os
from dataclasses import dataclass
from pathlib import Path

from .. import textfiles
from . import layout

_SYNCHRONIZE = 0x00100000
_ACCESS_DENIED = 5
_WAIT_EXITED = 0
_WAIT_TIMEOUT = 0x00000102
_WAIT_FAILED = 0xFFFFFFFF


@dataclass(frozen=True)
class Endpoint:
    url: str
    key: str
    pid: int
    started: str

    def mark(self) -> dict:
        keys = layout.names()["endpoints"]
        return {keys["pid"]: self.pid, keys["started_utc"]: self.started}

    def matches(self, mark: dict | None) -> bool:
        return bool(mark) and mark == self.mark()


def _windows_alive(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(_SYNCHRONIZE, False, pid)
    if not handle:
        return ctypes.get_last_error() == _ACCESS_DENIED
    try:
        state = kernel.WaitForSingleObject(handle, 0)
        if state == _WAIT_EXITED:
            return False
        return state in (_WAIT_TIMEOUT, _WAIT_FAILED)
    finally:
        kernel.CloseHandle(handle)


def _alive(pid: int) -> bool:
    if type(pid) is not int or not 0 < pid < 2**32:
        return False
    if os.name == "nt":
        return _windows_alive(pid)
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, OverflowError):
        return False
    except PermissionError:
        return True
    return True


def _read(path: Path) -> Endpoint | None:
    keys = layout.names()["endpoints"]
    try:
        data = json.loads(textfiles.read(path))
        found = Endpoint(str(data[keys["endpoint"]]), str(data[keys["key"]]), data[keys["pid"]], str(data[keys["started_utc"]]))
        return found if _alive(found.pid) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def live(folder: Path, mark: dict | None = None) -> list[Endpoint]:
    extension = str(layout.names()["work"]["extension"])
    paths = sorted(folder.glob(f"*{extension}")) if folder.is_dir() else []
    found = sorted((e for e in (_read(p) for p in paths) if e is not None), key=lambda e: e.started, reverse=True)
    return sorted(found, key=lambda e: not e.matches(mark))
