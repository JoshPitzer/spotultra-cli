import ctypes
import json
import os
import subprocess
import sys
from ctypes import wintypes
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from spotultra.exchange import endpoint


@pytest.fixture
def windows_api(monkeypatch):
    kernel = SimpleNamespace(
        OpenProcess=Mock(return_value=2**33 + 1),
        WaitForSingleObject=Mock(return_value=0x102),
        CloseHandle=Mock(return_value=True),
    )
    loader = Mock(return_value=kernel)
    error = Mock(return_value=87)
    monkeypatch.setattr(ctypes, "WinDLL", loader, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", error, raising=False)
    monkeypatch.setattr(endpoint, "os", SimpleNamespace(name="nt"))
    return kernel, loader, error


@pytest.mark.parametrize(("state", "alive"), [(0x102, True), (0, False), (0xFFFFFFFF, True), (0x80, False)])
def test_windows_process_check_only_observes_and_closes_its_handle(windows_api, state, alive):
    kernel, loader, _ = windows_api
    kernel.WaitForSingleObject.return_value = state
    assert endpoint._alive(123) is alive
    loader.assert_called_once_with("kernel32", use_last_error=True)
    kernel.OpenProcess.assert_called_once_with(0x00100000, False, 123)
    kernel.WaitForSingleObject.assert_called_once_with(2**33 + 1, 0)
    kernel.CloseHandle.assert_called_once_with(2**33 + 1)
    assert kernel.OpenProcess.restype is wintypes.HANDLE
    assert kernel.OpenProcess.argtypes == (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    assert kernel.WaitForSingleObject.argtypes == (wintypes.HANDLE, wintypes.DWORD)
    assert kernel.WaitForSingleObject.restype is wintypes.DWORD
    assert kernel.CloseHandle.argtypes == (wintypes.HANDLE,)


@pytest.mark.parametrize(("error", "alive"), [(87, False), (5, True), (6, False)])
def test_windows_open_failure_handles_invalid_and_inaccessible_processes(windows_api, error, alive):
    kernel, _, last_error = windows_api
    kernel.OpenProcess.return_value = None
    last_error.return_value = error
    assert endpoint._alive(123) is alive
    kernel.WaitForSingleObject.assert_not_called()
    kernel.CloseHandle.assert_not_called()


def test_windows_process_handle_is_closed_if_inspection_raises(windows_api):
    kernel, _, _ = windows_api
    kernel.WaitForSingleObject.side_effect = OSError("inspection failed")
    with pytest.raises(OSError, match="inspection failed"):
        endpoint._alive(123)
    kernel.CloseHandle.assert_called_once_with(2**33 + 1)


@pytest.mark.parametrize("pid", [0, -1, True, False, "123", 1.5, None, 2**32, 10**100])
def test_invalid_pid_never_reaches_an_operating_system_process_api(windows_api, pid):
    _, loader, _ = windows_api
    assert endpoint._alive(pid) is False
    loader.assert_not_called()


@pytest.mark.parametrize(("failure", "alive"), [(None, True), (ProcessLookupError(), False), (PermissionError(), True), (OverflowError(), False)])
def test_posix_keeps_signal_zero_existence_semantics(monkeypatch, failure, alive):
    kill = Mock(side_effect=failure)
    monkeypatch.setattr(endpoint, "os", SimpleNamespace(name="posix", kill=kill))
    assert endpoint._alive(123) is alive
    kill.assert_called_once_with(123, 0)


def _record(folder, name, pid, started="2026-11-29T00:00:00Z"):
    path = folder / (name + ".json")
    path.write_text(json.dumps({"endpoint": name, "key": "test-key", "pid": pid, "started_utc": started}))
    return path


def test_endpoint_discovery_skips_bad_records_without_discarding_live_candidates(tmp_path, windows_api):
    kernel, _, error = windows_api
    _record(tmp_path, "invalid-pid", -1)
    _record(tmp_path, "boolean-pid", True)
    _record(tmp_path, "string-pid", "123")
    _record(tmp_path, "stale", 100)
    _record(tmp_path, "exited", 101)
    _record(tmp_path, "inaccessible", 102)
    _record(tmp_path, "failed-inspection", 103)
    _record(tmp_path, "live", 104, "2026-11-29T01:00:00Z")
    (tmp_path / "broken.json").write_text("{")
    (tmp_path / "list.json").write_text("[]")
    (tmp_path / "directory.json").mkdir()
    error.return_value = 87
    kernel.OpenProcess.side_effect = lambda access, inherit, pid: None if pid == 100 else pid

    def wait(handle, timeout):
        if handle == 103:
            raise OSError("failed inspection")
        return 0 if handle == 101 else 0x102

    kernel.WaitForSingleObject.side_effect = wait
    found = endpoint.live(tmp_path)
    assert [item.pid for item in found] == [104, 102]
    assert sorted(call.args[0] for call in kernel.CloseHandle.call_args_list) == [101, 102, 103, 104]
    preferred = {"pid": 102, "started_utc": "2026-11-29T00:00:00Z"}
    assert [item.pid for item in endpoint.live(tmp_path, preferred)] == [102, 104]


def test_access_denied_keeps_endpoint_for_the_authenticated_connection(tmp_path, windows_api):
    kernel, _, error = windows_api
    _record(tmp_path, "inaccessible", 123)
    kernel.OpenProcess.return_value = None
    error.return_value = 5
    assert [item.pid for item in endpoint.live(tmp_path)] == [123]


def test_liveness_errors_in_one_record_do_not_abort_endpoint_discovery(tmp_path, monkeypatch):
    _record(tmp_path, "broken-process", 100)
    _record(tmp_path, "live", 101)

    def alive(pid):
        if pid == 100:
            raise OSError(87, "The parameter is incorrect")
        return True

    monkeypatch.setattr(endpoint, "_alive", alive)
    assert [item.pid for item in endpoint.live(tmp_path)] == [101]


@pytest.mark.skipif(os.name != "nt", reason="Native Windows process handles")
def test_windows_liveness_leaves_a_live_child_running_and_detects_its_exit(monkeypatch):
    monkeypatch.setattr(endpoint, "os", SimpleNamespace(name="nt"))
    with subprocess.Popen(
        [sys.executable, "-c", "import sys; print('ready', flush=True); sys.stdin.buffer.read(1)"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            assert process.stdout.readline().strip() == "ready"
            for _ in range(3):
                assert endpoint._alive(process.pid) is True
                assert process.poll() is None
            process.stdin.close()
            process.wait(timeout=10)
            assert endpoint._alive(process.pid) is False
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
