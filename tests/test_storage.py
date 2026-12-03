import errno
import io
import json
import ntpath
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from catalog_test_support import install_data_folder

from spotultra.core import storage
from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import inventory, logos, mapping, records, roots
from spotultra.core.profiling import files as profiling_files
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


@pytest.fixture
def sharing(monkeypatch):
    pauses = []
    monkeypatch.setattr(storage, "SHARING_ERRORS", (PermissionError,))
    monkeypatch.setattr(storage.time, "sleep", pauses.append)
    return pauses


def _held_for(attempts: int, action):
    calls = []

    def held(*args):
        calls.append(args)
        if len(calls) <= attempts:
            raise PermissionError(errno.EACCES, "held by another process")
        return action(*args)

    return held, calls


def test_shared_read_waits_while_another_process_replaces_the_file(tmp_path, monkeypatch, sharing):
    path = tmp_path / "manifest.json"
    path.write_bytes(b'{"images": []}\n')
    held, calls = _held_for(3, storage.textfiles.read)
    monkeypatch.setattr(storage.textfiles, "read", held)
    assert storage.read_shared(path) == '{"images": []}\n'
    assert len(calls) == 4
    assert sharing == [storage._limits()["sharing_delay"]] * 3


def test_shared_read_stops_after_the_configured_attempts(tmp_path, monkeypatch, sharing):
    held, calls = _held_for(sys.maxsize, storage.textfiles.read)
    monkeypatch.setattr(storage.textfiles, "read", held)
    with pytest.raises(PermissionError):
        storage.read_shared(tmp_path / "manifest.json")
    attempts = storage._limits()["sharing_attempts"]
    assert len(calls) == attempts
    assert len(sharing) == attempts - 1


def _catalog_root(root: Path) -> Path:
    return root


def _default_template(root: Path) -> Path:
    return records.report_templates_dir(root) / records.default_id(records.report_templates_index(root))


def _profiling_manifest(root: Path) -> Path:
    return profiling_files.manifest_path(profiling_files.user_folder(root))


@pytest.mark.parametrize(
    ("reader", "argument"),
    [
        (inventory.inventory, _catalog_root),
        (mapping.mapping, _catalog_root),
        (roots.read, _catalog_root),
        (logos.logos, _catalog_root),
        (records.template_record, _default_template),
        (profiling_files.read, _profiling_manifest),
        (lambda _: roots.tenant(), _catalog_root),
    ],
    ids=["inventory", "mapping", "scaffold", "logo_index", "template_record", "profiling_manifest", "tenant"],
)
def test_catalog_records_another_process_replaces_are_read_through_the_sharing_wait(tmp_path, monkeypatch, sharing, reader, argument):
    install_data_folder(tmp_path, monkeypatch)
    given = argument(Path(catalog_install.create()["catalog"]))
    held, calls = _held_for(1, storage.textfiles.read)
    monkeypatch.setattr(storage.textfiles, "read", held)
    reader(given)
    assert len(calls) >= 2 and sharing == [storage._limits()["sharing_delay"]]


def test_atomic_write_waits_while_a_reader_holds_the_target(tmp_path, monkeypatch, sharing):
    path = tmp_path / "manifest.json"
    path.write_bytes(b"old")
    held, calls = _held_for(2, os.replace)
    monkeypatch.setattr(storage.os, "replace", held)
    storage.atomic_write(path, b"new")
    assert path.read_bytes() == b"new"
    assert len(calls) == 3 and len(sharing) == 2
    assert sorted(tmp_path.iterdir()) == [path]


@pytest.mark.skipif(os.name == "nt", reason="Windows retries sharing conflicts")
def test_permission_errors_are_raised_at_once_outside_windows(tmp_path, monkeypatch):
    pauses = []
    monkeypatch.setattr(storage.time, "sleep", pauses.append)
    held, calls = _held_for(1, storage.textfiles.read)
    monkeypatch.setattr(storage.textfiles, "read", held)
    with pytest.raises(PermissionError):
        storage.read_shared(tmp_path / "manifest.json")
    assert len(calls) == 1 and pauses == []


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


def test_lock_writes_its_marker_byte_only_while_holding_the_lock(tmp_path, monkeypatch):
    path = tmp_path / "transaction.lock"
    acquire, sizes = storage._acquire, []

    def observed(stream):
        sizes.append(path.stat().st_size)
        return acquire(stream)

    monkeypatch.setattr(storage, "_acquire", observed)
    with storage.lock(path):
        assert path.stat().st_size == 1
    assert sizes == [0]
    path.write_bytes(b"\0")
    with storage.lock(path):
        assert path.stat().st_size == 1
    assert sizes == [0, 1]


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


@pytest.mark.parametrize("name", ["../lost", "dir/build", r"C:\build", r"..\lost", "/outside", "", "..", ".", "bad\x00name"])
def test_child_path_rejects_names_that_are_not_single_file_components(tmp_path, name):
    with pytest.raises(ProjectError, match="single file name"):
        storage.child_path(tmp_path, name, ".Report")


@pytest.mark.parametrize("target_kind", ["directory_symlink", "dangling_symlink", "file"])
def test_directory_publication_rejects_unsafe_existing_targets(tmp_path, target_kind):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    sentinel = outside / "retained"
    sentinel.write_text("retained")
    target = tmp_path / "build" / "Preview.Report"
    target.parent.mkdir()
    if target_kind == "file":
        target.write_text("original")
    else:
        target.symlink_to(outside if target_kind == "directory_symlink" else outside / "missing", target_is_directory=True)
    with pytest.raises(ProjectError, match="directory"), storage.staged_directory(target):
        pytest.fail("unsafe destination accepted")
    assert sentinel.read_text() == "retained"
    assert target.is_symlink() if target_kind != "file" else target.read_text() == "original"


def test_directory_commit_error_restores_previous_complete_build(tmp_path, monkeypatch):
    target = tmp_path / "preview.Report"
    target.mkdir()
    (target / "previous").touch()
    original = Path.replace

    with pytest.raises(OSError, match="cannot publish"), storage.staged_directory(target) as candidate:
        (candidate / "replacement").touch()

        def fail_publish(source, destination):
            if source == candidate and destination == target:
                raise OSError("cannot publish")
            return original(source, destination)

        monkeypatch.setattr(Path, "replace", fail_publish)
    assert [item.name for item in target.iterdir()] == ["previous"]
    assert list(tmp_path.iterdir()) == [target]


def test_directory_build_recovers_interrupted_commit_on_retry(tmp_path):
    target = tmp_path / "Preview.Report"
    backup = target.with_name(f".{target.name}.previous")
    backup.mkdir()
    (backup / "ready").touch()
    target.with_name(f".{target.name}.pending").write_bytes(os.fsencode(target.name))
    assert list(storage.pending_directories(tmp_path)) == [target]
    storage.recover_directory(target)
    assert (target / "ready").is_file()
    assert not backup.exists()
    assert list(storage.pending_directories(tmp_path)) == []
    with storage.staged_directory(target) as stage:
        (stage / "rebuilt").touch()
    assert [p.name for p in target.iterdir()] == ["rebuilt"]


def test_directory_builds_on_the_same_output_are_serialized(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    target = tmp_path / "Preview.Report"
    target.mkdir()
    (target / "before").touch()
    second_started = Event()

    def second_build():
        second_started.set()
        with storage.staged_directory(target) as stage:
            assert [p.name for p in target.iterdir()] == ["first"]
            (stage / "second").touch()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with storage.staged_directory(target) as stage:
            (stage / "first").touch()
            future = pool.submit(second_build)
            assert second_started.wait(timeout=5)
            assert [p.name for p in target.iterdir()] == ["before"]
        future.result(timeout=5)
    assert [p.name for p in target.iterdir()] == ["second"]


def test_committed_directory_survives_interrupted_backup_cleanup(tmp_path, monkeypatch):
    target = tmp_path / "Preview.Report"
    target.mkdir()
    (target / "old").touch()
    backup = target.with_name(f".{target.name}.previous")
    remove = storage.shutil.rmtree

    def delayed_cleanup(path, *args, **kwargs):
        if path == backup:
            raise PermissionError("try removing the previous build again")
        return remove(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(storage.shutil, "rmtree", delayed_cleanup)
        with storage.staged_directory(target) as stage:
            (stage / "new").touch()
    assert (target / "new").exists()
    assert (backup / "old").exists()
    with storage.staged_directory(target) as stage:
        assert (target / "new").exists()
        assert not backup.exists()
        (stage / "rebuilt").touch()
    assert list(tmp_path.iterdir()) == [target]


def test_lock_refuses_to_follow_symlinks(tmp_path):
    target = tmp_path / "existing"
    target.touch()
    path = tmp_path / "transaction.lock"
    path.symlink_to(target)
    with pytest.raises(ProjectError, match="symbolic link"), storage.lock(path):
        pytest.fail("symbolic link accepted")
    assert target.read_bytes() == b""
    assert path.is_symlink()


def test_directory_build_leaves_unrecognized_sibling_backup_intact(tmp_path):
    target = tmp_path / "Preview.Report"
    target.mkdir()
    backup = target.with_name(f".{target.name}.previous")
    backup.mkdir()
    (backup / "user-file").touch()
    with pytest.raises(ProjectError, match="occupies the backup path"), storage.staged_directory(target):
        pytest.fail("unowned backup accepted")
    assert (backup / "user-file").is_file()


@pytest.mark.parametrize(
    ("name", "reserved"),
    [
        ("CON", True),
        ("nul.json", True),
        ("com1 .txt", True),
        ("CONIN$", True),
        ("COM\u00b9", True),
        ("lpt\u00b3.log", True),
        ("Sales.", True),
        ("Sales ", True),
        ("a?b", True),
        ("a<b", True),
        ("a:b", True),
        ("a\x01b", True),
        ("Orders", False),
        ("console.json", False),
        ("lpt", False),
        ("COM0", False),
        ("Sales.json", False),
    ],
)
def test_windows_reserved_names_are_recognised_on_every_python(name, reserved):
    assert storage._windows_reserved(name) is reserved


@pytest.mark.skipif(not hasattr(ntpath, "isreserved"), reason="ntpath.isreserved is new in Python 3.13")
@pytest.mark.parametrize(
    "name", ["AUX", "CONOUT$", "com9.txt", "LPT\u00b2", "COM0", "Sales.", "Sales ", "a*b", 'a"b', "a|b", "a>b", "tab\tname", "Orders.json"]
)
def test_windows_reserved_names_match_the_standard_library(name):
    assert storage._windows_reserved(name) is ntpath.isreserved(name)
