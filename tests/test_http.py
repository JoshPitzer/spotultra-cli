from spotultra.service import http


def test_retries_throttled_requests(monkeypatch):
    calls = []
    replies = [http.Response(429, {"Retry-After": "0"}, ""), http.Response(503, {}, ""), http.Response(200, {}, {"ok": True})]
    monkeypatch.setattr(http, "_send", lambda *a: calls.append(a) or replies[len(calls) - 1])
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    monkeypatch.setattr(http.auth, "resource", lambda name: "aud")
    assert http.request("GET", "u").body == {"ok": True}
    assert len(calls) == 3


def test_does_not_retry_client_errors(monkeypatch):
    calls = []
    monkeypatch.setattr(http, "_send", lambda *a: calls.append(a) or http.Response(400, {}, "bad"))
    monkeypatch.setattr(http.auth, "resource", lambda name: "aud")
    assert http.request("GET", "u").status == 400
    assert len(calls) == 1


def test_waits_for_delay_stated_in_body():
    response = http.Response(429, {}, {"message": "Retry in 120 seconds."})
    assert http._delay(response, 0, 2) == 120
    assert http._delay(http.Response(429, {"Retry-After": "7"}, ""), 0, 2) == 7
    assert http._delay(http.Response(503, {}, ""), 2, 2) == 8
