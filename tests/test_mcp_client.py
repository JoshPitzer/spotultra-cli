import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest
from catalog_test_support import install_data_folder

from spotultra.errors import ServiceError
from spotultra.exchange import client, endpoint, layout

KEY = "secret"
REPLY = {"run_id": "r1", "step": 1, "status": "completed", "values": {}, "files": ["/data/downloads/cli/run/001/properties.json"]}


class _Handler(BaseHTTPRequestHandler):
    seen: ClassVar[list] = []
    stream = False

    def log_message(self, *args):
        pass

    def _send(self, status: int, body: str, kind: str = "application/json") -> None:
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") != f"Bearer {KEY}" or "Origin" in self.headers:
            self._send(403, json.dumps({"error": {"code": "denied", "message": "no"}}))
            return
        self.seen.append((message.get("method"), self.headers.get("MCP-Protocol-Version"), message.get("params")))
        if "id" not in message:
            self._send(202, "")
            return
        if message["method"] == "initialize":
            result = {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "cli"}}
        elif message["params"]["arguments"].get("hold_seconds", 1) > 60:
            result = {"content": [{"type": "text", "text": "Input validation error: hold_seconds must be at most 60"}], "isError": True}
        else:
            result = {"content": [{"type": "text", "text": json.dumps(REPLY)}], "isError": False}
        body = {"jsonrpc": "2.0", "id": message["id"], "result": result}
        if self.stream:
            self._send(200, f"event: message\ndata: {json.dumps(body)}\n\n", "text/event-stream")
        else:
            self._send(200, json.dumps(body))


@pytest.fixture
def mcp(tmp_path, monkeypatch):
    install_data_folder(tmp_path, monkeypatch)
    for name in list(os.environ):
        if name.lower().endswith("_proxy"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("no_proxy", "*")
    _Handler.seen, _Handler.stream = [], False
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    folder = layout.endpoints_folder()
    folder.mkdir(parents=True)
    yield folder, f"http://127.0.0.1:{server.server_address[1]}/mcp"
    server.shutdown()
    server.server_close()


def _publish(folder, url, key=KEY, pid=None, started="2026-11-23T10:00:00Z", name="a"):
    record = {"endpoint": url, "key": key, "pid": pid or os.getpid(), "started_utc": started}
    (folder / f"{name}.json").write_text(json.dumps(record))


def _dead_pid() -> int:
    done = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True, check=True)
    return int(done.stdout)


def test_the_client_initializes_then_calls_the_tool_and_reads_its_reply(mcp):
    folder, url = mcp
    _publish(folder, url)
    calls = client.connect()
    assert calls.call("read_workspace", {"workspace": "w"}) == REPLY
    assert [m for m, _, _ in _Handler.seen] == ["initialize", "notifications/initialized", "tools/call"]
    assert _Handler.seen[-1] == ("tools/call", "2025-06-18", {"name": "read_workspace", "arguments": {"workspace": "w"}})
    assert calls.mark() == {"pid": os.getpid(), "started_utc": "2026-11-23T10:00:00Z"}


def test_the_client_reads_a_reply_sent_as_an_event_stream(mcp):
    folder, url = mcp
    _publish(folder, url)
    _Handler.stream = True
    assert client.connect().call("read_workspace", {}) == REPLY


def test_a_refused_key_or_a_dead_process_is_passed_over(mcp):
    folder, url = mcp
    _publish(folder, url, key="wrong", started="2026-11-23T12:00:00Z", name="refused")
    _publish(folder, url, pid=_dead_pid(), started="2026-11-23T13:00:00Z", name="dead")
    _publish(folder, url, started="2026-11-23T11:00:00Z", name="good")
    assert client.connect().call("read_workspace", {}) == REPLY


def test_without_a_live_endpoint_the_client_says_the_mcp_is_not_running(mcp):
    with pytest.raises(ServiceError, match="no live Spotultra MCP endpoint record was found"):
        client.connect().call("read_workspace", {})


def test_a_resumed_run_prefers_the_process_it_started_with(mcp):
    folder, _ = mcp
    _publish(folder, "http://127.0.0.1:1/first", started="2026-11-23T10:00:00Z", name="first")
    _publish(folder, "http://127.0.0.1:1/second", started="2026-11-23T11:00:00Z", name="second")
    assert [e.url for e in endpoint.live(folder)] == ["http://127.0.0.1:1/second", "http://127.0.0.1:1/first"]
    mark = {"pid": os.getpid(), "started_utc": "2026-11-23T10:00:00Z"}
    assert next(e.url for e in endpoint.live(folder, mark)) == "http://127.0.0.1:1/first"


def test_a_tool_error_in_plain_text_is_passed_on(mcp):
    folder, url = mcp
    _publish(folder, url)
    with pytest.raises(ServiceError, match="refused the call to read_status: Input validation error: hold_seconds must be at most 60"):
        client.connect().call("read_status", {"hold_seconds": 61})


def test_mcp_handshake_and_call_use_the_configured_http_proxy(mcp, monkeypatch):
    folder, proxy_url = mcp
    monkeypatch.setenv("http_proxy", proxy_url.removesuffix("/mcp"))
    monkeypatch.setenv("no_proxy", "example.invalid")
    # No listener exists at the destination; only the proxy fixture can answer.
    _publish(folder, "http://127.0.0.1:1/mcp")
    assert client.connect().call("read_workspace", {}) == REPLY
    assert [m for m, _, _ in _Handler.seen] == ["initialize", "notifications/initialized", "tools/call"]


def test_mcp_connection_respects_no_proxy_for_the_endpoint(mcp, monkeypatch):
    folder, url = mcp
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    _publish(folder, url)
    assert client.connect().call("read_workspace", {}) == REPLY


def test_failed_proxy_does_not_fall_back_to_direct_mcp_access(mcp, monkeypatch):
    folder, url = mcp
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.setenv("no_proxy", "example.invalid")
    _publish(folder, url)
    with pytest.raises(ServiceError, match="listener refused"):
        client.connect().call("read_workspace", {})
    assert _Handler.seen == []
