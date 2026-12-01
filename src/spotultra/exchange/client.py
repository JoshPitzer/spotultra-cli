import errno
import json
import urllib.error
import urllib.request
from pathlib import Path

from .. import config
from ..errors import ServiceError
from . import endpoint, instructions, layout


class Unreachable(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _settings() -> dict:
    return layout.tools()["client"]


def _events(text: str) -> list:
    marker = str(_settings()["values"]["event_data"])
    found, data = [], []
    for line in [*text.splitlines(), ""]:
        if line.startswith(marker):
            data.append(line[len(marker) :].strip())
        elif not line.strip() and data:
            found.append(json.loads("\n".join(data)))
            data = []
    return found


def _message(text: str, kind: str, wanted) -> dict:
    members, values = _settings()["members"], _settings()["values"]
    try:
        found = _events(text) if kind.startswith(values["event_stream"]) else [json.loads(text)]
    except ValueError:
        raise ServiceError(instructions.text("mcp_unreadable")) from None
    return next((m for m in found if isinstance(m, dict) and m.get(members["id"]) == wanted), {})


def _refusal(error: urllib.error.HTTPError) -> tuple[str, str]:
    members = _settings()["members"]
    try:
        found = json.loads(error.read().decode()).get(members["error"]) or {}
    except (ValueError, AttributeError, OSError):
        found = {}
    if not isinstance(found, dict):
        found = {}
    return str(found.get(members["code"]) or error.code), str(found.get(members["message"]) or error.reason)


def _network_failure(error: OSError) -> Unreachable:
    reason = getattr(error, "reason", error)
    code = getattr(reason, "winerror", None) or getattr(reason, "errno", None)
    if isinstance(reason, PermissionError) or code in (errno.EPERM, errno.EACCES):
        kind = "permission"
    elif isinstance(reason, TimeoutError) or code == errno.ETIMEDOUT:
        kind = "timeout"
    elif isinstance(reason, ConnectionRefusedError) or code == errno.ECONNREFUSED:
        kind = "refused"
    else:
        kind = "unreachable"
    shown = code if isinstance(code, int) else instructions.text("mcp_network_code_unknown")
    return Unreachable(instructions.text("mcp_connection_" + kind, code=shown))


class Connection:
    def __init__(self, found: endpoint.Endpoint):
        self.endpoint = found
        self.version: str | None = None
        self.counter = 0
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler())

    def _headers(self) -> dict:
        names, values = _settings()["headers"], _settings()["values"]
        headers = {
            names["content_type"]: values["json"],
            names["accept"]: values["accept"],
            names["authorization"]: values["bearer"].format(key=self.endpoint.key),
        }
        return {**headers, names["protocol"]: self.version} if self.version else headers

    def _post(self, body: dict, timeout: float | None = None) -> tuple[str, str]:
        request = urllib.request.Request(self.endpoint.url, data=json.dumps(body).encode(), headers=self._headers(), method="POST")
        try:
            with self.opener.open(request, **({"timeout": timeout} if timeout is not None else {})) as response:
                return response.read().decode(), str(response.headers.get(_settings()["headers"]["content_type"]) or "")
        except urllib.error.HTTPError as error:
            code, message = _refusal(error)
            if code == _settings()["refusals"]["denied"]:
                raise Unreachable(instructions.text("mcp_connection_denied")) from None
            raise ServiceError(instructions.text("mcp_refused", code=code, message=message)) from None
        except OSError as error:
            raise _network_failure(error) from None

    def _request(self, method: str, params: dict, timeout: float | None = None) -> dict:
        members = _settings()["members"]
        self.counter += 1
        text, kind = self._post(
            {members["jsonrpc"]: _settings()["jsonrpc"], members["id"]: self.counter, members["method"]: method, members["params"]: params}, timeout
        )
        reply = _message(text, kind, self.counter)
        failure = reply.get(members["error"])
        if isinstance(failure, dict):
            raise ServiceError(instructions.text("mcp_refused", code=failure.get(members["code"]), message=failure.get(members["message"])))
        result = reply.get(members["result"])
        if not isinstance(result, dict):
            raise ServiceError(instructions.text("mcp_unreadable"))
        return result

    def open(self) -> None:
        settings, members = _settings(), _settings()["members"]
        info = {members["name"]: settings["name"], members["version"]: settings["version"]}
        params = {members["protocol_version"]: settings["protocol_version"], members["capabilities"]: {}, members["client_info"]: info}
        result = self._request(settings["methods"]["initialize"], params, settings["connect_timeout_seconds"])
        self.version = str(result.get(members["protocol_version"]) or settings["protocol_version"])
        self._post(
            {members["jsonrpc"]: settings["jsonrpc"], members["method"]: settings["methods"]["initialized"]}, settings["connect_timeout_seconds"]
        )

    def call(self, tool: str, arguments: dict) -> dict:
        members = _settings()["members"]
        result = self._request(_settings()["methods"]["call"], {members["name"]: tool, members["arguments"]: arguments})
        texts = [t for t in (c.get(members["text"]) for c in result.get(members["content"]) or [] if isinstance(c, dict)) if isinstance(t, str)]
        try:
            reply = json.loads(texts[0])
        except (IndexError, ValueError):
            reply = None
        if isinstance(reply, dict):
            return reply
        if result.get(members["is_error"]) and texts:
            raise ServiceError(instructions.text("mcp_tool_error", tool=tool, message=texts[0]))
        raise ServiceError(instructions.text("mcp_unreadable"))


class Client:
    def __init__(self, folder: Path, mark: dict | None = None):
        self.folder, self.preferred = folder, mark
        self.connection: Connection | None = None
        self.tried: set[endpoint.Endpoint] = set()
        self.failures: list[str] = []

    def mark(self) -> dict | None:
        return self.connection.endpoint.mark() if self.connection is not None else None

    def _connect(self) -> Connection:
        for found in endpoint.live(self.folder, self.preferred):
            if found in self.tried:
                continue
            made = Connection(found)
            try:
                made.open()
            except Unreachable as error:
                self.failures.append(error.reason)
                self.tried.add(found)
                continue
            return made
        if self.failures:
            raise ServiceError(instructions.text("mcp_connection_failed", reasons=config.listed(dict.fromkeys(self.failures))))
        raise ServiceError(instructions.text("mcp_not_running", folder=self.folder))

    def call(self, tool: str, arguments: dict) -> dict:
        while True:
            if self.connection is None:
                self.connection = self._connect()
            try:
                return self.connection.call(tool, arguments)
            except Unreachable as error:
                self.failures.append(error.reason)
                self.tried.add(self.connection.endpoint)
                self.connection = None


def connect(mark: dict | None = None) -> Client:
    return Client(layout.endpoints_folder(), mark)
