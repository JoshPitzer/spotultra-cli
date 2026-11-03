import json
import re
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

from .. import config
from ..errors import ServiceError
from . import auth


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict
    body: object

    def ok(self, what: str) -> object:
        if self.status >= 300:
            raise ServiceError(f"{what}: HTTP {self.status}: {str(self.body)[:600]}")
        return self.body


def request(
    method: str,
    url: str,
    body: object = None,
    audience: str | None = None,
    retry: bool = True,
    content_type: str = "application/json",
    retry_status: set[int] | None = None,
) -> Response:
    policy = config.section("http")
    retry_status = set(policy.get("retry_status") or []) if retry_status is None else retry_status
    attempts = int(policy.get("max_retries", 0)) + 1 if retry else 1
    for attempt in range(attempts):
        response = _send(method, url, body, audience or auth.resource("fabric"), content_type)
        if response.status not in retry_status or attempt == attempts - 1:
            return response
        time.sleep(_delay(response, attempt, float(policy.get("backoff_seconds", 1))))
    return response


def _send(method: str, url: str, body: object, audience: str, content_type: str = "application/json") -> Response:
    data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + auth.token(audience))
    req.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(req) as r:
            return Response(r.status, dict(r.headers), _decode(r.read()))
    except urllib.error.HTTPError as e:
        return Response(e.code, dict(e.headers), _decode(e.read()))


def _delay(response: Response, attempt: int, backoff: float) -> float:
    retry_after = response.headers.get("Retry-After") or response.headers.get("retry-after")
    if retry_after and str(retry_after).isdigit():
        return float(retry_after)
    stated = re.search(r"retry in (\d+) seconds", str(response.body), re.I)
    if stated:
        return float(stated.group(1))
    return backoff * (2**attempt)


def multipart(field: str, filename: str, data: bytes) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    disposition = f'form-data; name="{field}"; filename="{filename.replace(chr(34), "")}"'
    head = f"--{boundary}\r\nContent-Disposition: {disposition}\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
    return head + data + f"\r\n--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def polls(cap: float) -> Iterator[float]:
    delay = float(config.section("http").get("poll_seconds", 1))
    while True:
        yield min(delay, cap)
        delay *= 1.5


def wait_operation(response: Response, what: str) -> str | None:
    location = response.headers.get("Location") or response.headers.get("location")
    delays = polls(float(response.headers.get("Retry-After", 3)))
    while location:
        time.sleep(next(delays))
        poll = request("GET", location)
        state = poll.body.get("status") if isinstance(poll.body, dict) else None
        if state == "Succeeded":
            return location
        if state == "Failed":
            raise ServiceError(f"{what} rejected:\n" + _summarize((poll.body.get("error") or {}).get("message", str(poll.body))))
    return None


def operation_result(response: Response, what: str) -> object:
    if response.status != 202:
        return response.ok(what)
    location = wait_operation(response, what)
    if not location:
        raise ServiceError(f"{what}: the service accepted the request without an operation to follow")
    return request("GET", f"{location}/result").ok(what)


def _decode(raw: bytes) -> object:
    text = raw.decode()
    return json.loads(text) if text.strip().startswith(("{", "[")) else text


def _summarize(message: str) -> str:
    parts = {re.sub(r"'pages/[^']+'", "'<visual>'", m.strip()) for m in message.split("\r\n\r\n") if m.strip()}
    return "\n".join(p[:400] for p in sorted(parts)[:15])
