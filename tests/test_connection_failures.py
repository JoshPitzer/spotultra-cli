import errno
import io
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

from spotultra.errors import ServiceError
from spotultra.exchange import client, endpoint

SECRET = "private-endpoint-credential"


def _connection():
    return client.Connection(endpoint.Endpoint("http://127.0.0.1:1/mcp", SECRET, 1, "start"))


@pytest.mark.parametrize(
    ("failure", "message", "number"),
    [
        (PermissionError(errno.EPERM, SECRET), "local network permission denied", errno.EPERM),
        (PermissionError(errno.EACCES, SECRET), "local network permission denied", errno.EACCES),
        (TimeoutError(errno.ETIMEDOUT, SECRET), "handshake timed out", errno.ETIMEDOUT),
        (ConnectionRefusedError(errno.ECONNREFUSED, SECRET), "listener refused", errno.ECONNREFUSED),
        (OSError(errno.ENETUNREACH, SECRET), "endpoint is unreachable", errno.ENETUNREACH),
    ],
)
@pytest.mark.parametrize("wrapped", [False, True])
def test_network_failures_keep_the_category_and_os_code_without_secrets(failure, message, number, wrapped):
    connection = _connection()

    def fail(*args, **kwargs):
        raise urllib.error.URLError(failure) if wrapped else failure

    connection.opener = SimpleNamespace(open=fail)
    with pytest.raises(client.Unreachable) as caught:
        connection.open()
    assert message in caught.value.reason and f"OS error {number}" in caught.value.reason
    assert SECRET not in str(caught.value)


def test_windows_permission_failure_keeps_native_code_and_recovery():
    failure = PermissionError(errno.EACCES, SECRET)
    failure.winerror = 10013
    reason = client._network_failure(urllib.error.URLError(failure)).reason
    assert "local network permission denied" in reason and "OS error 10013" in reason
    assert "permission mechanism" in reason and "retry the same command" in reason
    assert SECRET not in reason


def test_error_without_numeric_code_remains_actionable_and_private():
    failure = client._network_failure(urllib.error.URLError(SECRET))
    assert "unreachable" in failure.reason and "OS error unknown" in failure.reason
    assert SECRET not in failure.reason


def test_authentication_failure_is_distinct_from_missing_endpoint():
    connection = _connection()

    def deny(*args, **kwargs):
        body = io.BytesIO(json.dumps({"error": {"code": "denied", "message": SECRET}}).encode())
        raise urllib.error.HTTPError(connection.endpoint.url, 403, SECRET, {}, body)

    connection.opener = SimpleNamespace(open=deny)
    with pytest.raises(client.Unreachable, match="authentication rejected") as caught:
        connection.open()
    assert SECRET not in str(caught.value)


def test_blocked_endpoints_produce_permission_recovery_without_repeated_attempts(monkeypatch, tmp_path):
    found = [_connection().endpoint, endpoint.Endpoint("http://127.0.0.1:2/mcp", SECRET, 2, "next")]
    attempts = []
    monkeypatch.setattr(endpoint, "live", lambda *args: found)

    def blocked(connection):
        attempts.append(connection.endpoint)
        raise client._network_failure(PermissionError(errno.EPERM, SECRET))

    monkeypatch.setattr(client.Connection, "open", blocked)
    calls = client.Client(tmp_path)
    for _ in range(2):
        with pytest.raises(ServiceError, match="local network permission denied") as caught:
            calls.call("read_workspace", {})
        assert "no live" not in str(caught.value) and SECRET not in str(caught.value)
        assert str(caught.value).count("local network permission denied") == 1
    assert attempts == found


def test_unreachable_candidate_does_not_hide_a_working_endpoint(monkeypatch, tmp_path):
    first = _connection().endpoint
    second = endpoint.Endpoint("http://127.0.0.1:2/mcp", SECRET, 2, "next")
    monkeypatch.setattr(endpoint, "live", lambda *args: [first, second])

    def open(connection):
        if connection.endpoint == first:
            raise client._network_failure(ConnectionRefusedError(errno.ECONNREFUSED, SECRET))

    monkeypatch.setattr(client.Connection, "open", open)
    monkeypatch.setattr(client.Connection, "call", lambda *args: {"status": "completed"})
    calls = client.Client(tmp_path)
    assert calls.call("read_workspace", {}) == {"status": "completed"}
    assert calls.mark() == second.mark()


def test_transport_failure_after_connection_keeps_the_reason(monkeypatch, tmp_path):
    found = _connection().endpoint
    monkeypatch.setattr(endpoint, "live", lambda *args: [found])
    monkeypatch.setattr(client.Connection, "open", lambda *args: None)

    def blocked(*args):
        raise client._network_failure(PermissionError(errno.EPERM, SECRET))

    monkeypatch.setattr(client.Connection, "call", blocked)
    with pytest.raises(ServiceError, match="local network permission denied"):
        client.Client(tmp_path).call("read_workspace", {})


def test_no_endpoint_record_still_has_its_own_recovery(monkeypatch, tmp_path):
    monkeypatch.setattr(endpoint, "live", lambda *args: [])
    with pytest.raises(ServiceError, match="no live Spotultra MCP endpoint record") as caught:
        client.Client(tmp_path).call("read_workspace", {})
    assert "permission denied" not in str(caught.value)


class _Response(io.BytesIO):
    def __init__(self, body):
        super().__init__(json.dumps(body).encode())
        self.headers = {"Content-Type": "application/json"}


def test_only_the_handshake_gets_the_configured_timeout():
    connection, seen = _connection(), []
    timeout = client._settings()["connect_timeout_seconds"]
    assert isinstance(timeout, (int, float)) and timeout > 0

    def open(request, **kwargs):
        message = json.loads(request.data)
        method = message["method"]
        seen.append((method, kwargs))
        result = {"protocolVersion": "2025-11-25"} if method == "initialize" else {"content": [{"type": "text", "text": '{"status":"completed"}'}]}
        return _Response({"jsonrpc": "2.0", "id": message.get("id"), "result": result})

    connection.opener = SimpleNamespace(open=open)
    connection.open()
    assert connection.call("read_status", {"hold_seconds": 60}) == {"status": "completed"}
    assert seen == [("initialize", {"timeout": timeout}), ("notifications/initialized", {"timeout": timeout}), ("tools/call", {})]


def test_constructing_a_client_does_not_probe_endpoints(monkeypatch):
    monkeypatch.setattr(endpoint, "live", lambda *args: pytest.fail("construction must stay offline"))
    assert client.Client(Path("unused")).mark() is None
