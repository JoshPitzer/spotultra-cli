from spotultra.service import http, powerbi


def _service(monkeypatch, polls, headers=None):
    history = [[{"id": 5, "requestId": "old", "status": "Completed"}], *polls]
    sent = []

    def call(method, path, body=None, retry=True):
        sent.append((method, path))
        if method == "POST":
            return http.Response(202, headers or {}, "")
        entries = history.pop(0) if len(history) > 1 else history[0]
        return http.Response(200, {}, {"value": entries})

    monkeypatch.setattr(powerbi, "_call", call)
    monkeypatch.setattr(powerbi.time, "sleep", lambda s: None)
    monkeypatch.setattr(powerbi.fabric, "is_personal", lambda w: False)
    return sent


def test_wait_ignores_the_previous_refresh_until_its_own_appears(monkeypatch):
    old = {"id": 5, "requestId": "old", "status": "Completed"}
    polls = [[old], [{"id": 6, "requestId": "new", "status": "Unknown"}, old], [{"id": 6, "requestId": "new", "status": "Completed"}, old]]
    _service(monkeypatch, polls)
    result = powerbi.refresh("ws", "m")
    assert (result["status"], result["id"]) == ("Completed", 6)


def test_wait_matches_the_request_id_header(monkeypatch):
    old = {"id": 5, "requestId": "old", "status": "Completed"}
    mine = {"id": 6, "requestId": "MINE", "status": "Failed"}
    later = {"id": 7, "requestId": "other", "status": "Completed"}
    _service(monkeypatch, [[old], [later, mine, old]], {"RequestId": "mine"})
    result = powerbi.refresh("ws", "m")
    assert (result["status"], result["id"]) == ("Failed", 6)


def test_wait_without_history_takes_the_first_entry(monkeypatch):
    def call(method, path, body=None, retry=True):
        if method == "POST":
            return http.Response(202, {}, "")
        call.n += 1
        return http.Response(200, {}, {"value": [] if call.n < 3 else [{"id": 1, "requestId": "r", "status": "Completed"}]})

    call.n = 0
    monkeypatch.setattr(powerbi, "_call", call)
    monkeypatch.setattr(powerbi.time, "sleep", lambda s: None)
    monkeypatch.setattr(powerbi.fabric, "is_personal", lambda w: False)
    assert powerbi.refresh("ws", "m")["id"] == 1
