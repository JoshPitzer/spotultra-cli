import errno
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from spotultra.core import storage
from spotultra.errors import ProjectError


def test_atomic_publication_replaces_only_after_the_complete_payload_exists(tmp_path, monkeypatch):
    path = tmp_path / "record.json"
    old = {"value": "original"}
    new = {"value": "replacement" * 1000}
    path.write_text(json.dumps(old))
    replace = os.replace
    observed = []

    def publish(source, destination):
        observed.append((Path(source), Path(destination)))
        assert Path(source).parent == path.parent
        assert Path(source) != path
        assert json.loads(Path(source).read_text()) == new
        assert json.loads(path.read_text()) == old
        replace(source, destination)

    monkeypatch.setattr(storage.os, "replace", publish)
    storage.atomic_json(path, new)
    assert json.loads(path.read_text()) == new
    assert len(observed) == 1
    assert sorted(tmp_path.iterdir()) == [path]


def test_atomic_publication_failure_preserves_the_old_file_and_removes_its_temporary(tmp_path, monkeypatch):
    path = tmp_path / "record.json"
    path.write_bytes(b"old")

    def fail(source, destination):
        raise OSError("publication failed")

    monkeypatch.setattr(storage.os, "replace", fail)
    with pytest.raises(OSError, match="publication failed"):
        storage.atomic_write(path, b"new" * 1000)
    assert path.read_bytes() == b"old"
    assert sorted(tmp_path.iterdir()) == [path]


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_atomic_publication_preserves_existing_access_mode(tmp_path):
    path = tmp_path / "record.json"
    path.write_bytes(b"old")
    path.chmod(0o640)
    storage.atomic_text(path, "new")
    assert path.stat().st_mode & 0o777 == 0o640


def test_lock_releases_on_body_failure_and_clears_its_file(tmp_path):
    path = tmp_path / "transaction.lock"
    with pytest.raises(RuntimeError, match="failed operation"), storage.lock(path):
        assert path.is_file()
        raise RuntimeError("failed operation")
    assert not path.exists()
    with storage.lock(path, timeout=0):
        assert path.is_file()
    assert not path.exists()


def test_waiter_reopens_a_lock_file_the_owner_removed(tmp_path):
    path = tmp_path / "transaction.lock"
    ready = tmp_path / "ready"
    script = (
        "from pathlib import Path\nimport sys,time\nfrom spotultra.core import storage\n"
        "with storage.lock(Path(sys.argv[1])):\n Path(sys.argv[2]).write_text('ready')\n time.sleep(0.5)\n"
    )
    process = subprocess.Popen([sys.executable, "-c", script, str(path), str(ready)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 10
        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert ready.exists(), process.poll()
        with storage.lock(path, timeout=10):
            assert path.is_file() and storage._current(path.open("rb"), path)
    finally:
        process.communicate(timeout=10)
    assert not path.exists()


def test_cross_process_lock_times_out_and_recovers_after_owner_death(tmp_path):
    path = tmp_path / "transaction.lock"
    ready = tmp_path / "ready"
    script = (
        "from pathlib import Path\nimport sys,time\nfrom spotultra.core import storage\n"
        "with storage.lock(Path(sys.argv[1])):\n Path(sys.argv[2]).write_text('ready')\n time.sleep(30)\n"
    )
    process = subprocess.Popen([sys.executable, "-c", script, str(path), str(ready)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 10
        while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert ready.exists(), process.poll()
        with pytest.raises(ProjectError, match="another SpotUltra process"), storage.lock(path, timeout=0.1):
            pass
    finally:
        process.terminate()
        process.communicate(timeout=10)
    with storage.lock(path, timeout=1):
        assert path.is_file()


def test_windows_locking_uses_the_same_first_byte_and_only_retries_conflicts(monkeypatch):
    calls = []

    class Stream(io.BytesIO):
        def fileno(self):
            return 7

    def locking(descriptor, mode, count):
        calls.append((descriptor, mode, count))

    monkeypatch.setattr(storage, "os", SimpleNamespace(name="nt"))
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(LK_NBLCK=10, LK_UNLCK=20, locking=locking))
    stream = Stream(b"x")
    assert storage._acquire(stream)
    storage._release(stream)
    assert calls == [(7, 10, 1), (7, 20, 1)]
    assert stream.tell() == 0

    def conflict(*args):
        raise OSError(errno.EACCES, "locked")

    monkeypatch.setattr(sys.modules["msvcrt"], "locking", conflict)
    assert not storage._acquire(stream)

    def broken(*args):
        raise OSError(errno.EIO, "broken")

    monkeypatch.setattr(sys.modules["msvcrt"], "locking", broken)
    with pytest.raises(OSError, match="broken"):
        storage._acquire(stream)
