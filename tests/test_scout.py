import io

import pytest

from lib import scout


class HttpError(Exception):
    def __init__(self, code, reason=None):
        super().__init__("HTTP %d" % code)
        self.code = code
        self.reason = reason


class FakeScout(scout.Scout):
    """Scout with the network layer replaced by in-memory timer state."""

    def __init__(self, timers=None):
        self._init_state()
        self.base_url = "http://babybuddy.test/api/"
        self.children = [1]
        self.child_index = 0
        self.timers = list(timers or [])
        self.calls = []

    def list_timers(self, child_id):
        return list(self.timers)

    def set_timer(self, child_id, activity):
        self.calls.append(("set", activity))
        timer = {"id": 99, "name": activity, "child": child_id}
        self.timers.append(timer)
        return timer

    def clear_timer(self, timer_id):
        self.calls.append(("clear", timer_id))
        self.timers = [timer for timer in self.timers if timer["id"] != timer_id]


def timer(timer_id, name="sleep", child=1):
    return {"id": timer_id, "name": name, "child": child}


def test_start_when_no_timer(monkeypatch):
    s = FakeScout()
    monkeypatch.setattr(scout, "send_api_request", lambda *args, **kwargs: {})

    result = s.resolve_timers(1, "sleep", label="Sleep")

    assert result == {"label": "Sleep", "started": True, "id": 99}
    assert s.calls == [("set", "sleep")]


def test_stop_stops_every_duplicate(monkeypatch):
    s = FakeScout([timer(5), timer(6)])
    sent = []

    def fake_request(base_url, path, data=None, **kwargs):
        sent.append(dict(data))
        return {}

    monkeypatch.setattr(scout, "send_api_request", fake_request)

    result = s.resolve_timers(1, "sleep", label="Sleep")

    assert result == {"label": "Sleep", "started": False, "id": 5}
    assert [payload["timer"] for payload in sent] == [5, 6]


class Response:
    def __init__(self, status_code, content=b""):
        self.status_code = status_code
        self.content = content


@pytest.mark.parametrize("status", [400, 401, 404, 502])
def test_http_errors_carry_their_code_on_micropython(status):
    with pytest.raises(scout.ApiError) as caught:
        scout._parse_json_response(Response(status, b"{}"), "http://x/")

    assert caught.value.code == status
    # MicroPython cannot set attributes on a built-in exception instance, so
    # it must be our own subclass (CPython would not notice the difference).
    assert type(caught.value) is not ValueError


def test_no_content_is_success():
    assert scout._parse_json_response(Response(204), "http://x/") is None


@pytest.mark.parametrize("code", [400, 401, 403, 429])
def test_other_4xx_keeps_the_running_timer(monkeypatch, code):
    s = FakeScout([timer(5)])

    def fake_request(*args, **kwargs):
        raise HttpError(code)

    monkeypatch.setattr(scout, "send_api_request", fake_request)

    with pytest.raises(HttpError):
        s.resolve_timers(1, "sleep", label="Sleep")

    assert s.timers == [timer(5)]


def test_too_long_clears_the_stale_timer(monkeypatch):
    s = FakeScout([timer(5)])

    def fake_request(*args, **kwargs):
        raise HttpError(400, scout.TOO_LONG)

    monkeypatch.setattr(scout, "send_api_request", fake_request)

    with pytest.raises(HttpError):
        s.resolve_timers(1, "sleep", label="Sleep")

    assert ("clear", 5) in s.calls
    assert s.timers == []


def test_network_error_does_not_clear_a_running_timer(monkeypatch):
    s = FakeScout([timer(5)])

    def fake_request(*args, **kwargs):
        raise OSError("connection reset")

    monkeypatch.setattr(scout, "send_api_request", fake_request)

    with pytest.raises(OSError):
        s.resolve_timers(1, "sleep", label="Sleep")

    # The stop may have failed cleanly: keep the timer so the retry can stop it.
    assert ("clear", 5) not in s.calls
    assert s.timers == [timer(5)]


def test_network_error_but_stop_applied_is_success(monkeypatch):
    s = FakeScout([timer(5)])

    def fake_request(*args, **kwargs):
        # The server applied the stop; the response was lost.
        s.timers = []
        raise OSError("response lost")

    monkeypatch.setattr(scout, "send_api_request", fake_request)

    result = s.resolve_timers(1, "sleep", label="Sleep")

    assert result == {"label": "Sleep", "started": False, "id": 5}


def test_network_error_but_start_applied_is_success(monkeypatch):
    s = FakeScout()

    def lost_set_timer(child_id, activity):
        s.timers.append(timer(7, activity, child_id))
        raise OSError("response lost")

    s.set_timer = lost_set_timer

    result = s.resolve_timers(1, "sleep", label="Sleep")

    assert result == {"label": "Sleep", "started": True, "id": 7}


def test_send_data_does_not_mutate_the_callers_dict(monkeypatch):
    captured = {}

    def fake_request(base_url, path, data=None, **kwargs):
        captured.update(data)
        return {}

    monkeypatch.setattr(scout, "send_api_request", fake_request)
    s = FakeScout()
    payload = {"wet": True}

    s.send_data(1, "changes", payload)

    assert payload == {"wet": True}
    assert captured == {"wet": True, "child": 1}


def test_base_url_gets_a_trailing_slash(monkeypatch):
    monkeypatch.setattr(scout.Scout, "init_children", lambda self, timeout=5: None)

    assert scout.Scout("http://babybuddy.test/api").base_url == "http://babybuddy.test/api/"
    assert scout.Scout("http://babybuddy.test/api/").base_url == "http://babybuddy.test/api/"


ACCESS_PAGE = "<title>Sign in \u30fb Cloudflare Access</title>".encode()


@pytest.mark.parametrize("status, body, reason", [
    (200, ACCESS_PAGE, "Access blocked"),
    (403, ACCESS_PAGE, "Access blocked"),
    (200, b"<html>captive portal</html>", "Bad response"),
    (302, b"", "Bad response"),
    (401, b'{"detail":"Invalid token."}', "Bad BB token"),
    (403, b'{"detail":"Invalid token."}', "Bad BB token"),
    (403, b"<html>blocked</html>", "Rejected (403)"),
    (400, b"{}", "Rejected (400)"),
    (400, b'{"non_field_errors":["Duration too long."]}', "Timer too long"),
    (400, b'{"x":["Another entry intersects the specified time period."]}', "Overlaps entry"),
    (404, b"", "Rejected (404)"),
    (502, b"<html>Bad gateway</html>", "BabyBuddy down"),
    (530, None, "BabyBuddy down"),
])
def test_response_reasons(status, body, reason):
    with pytest.raises(scout.ApiError) as caught:
        scout._parse_json_response(Response(status, body), "http://x/")

    assert scout.error_reason(caught.value) == reason
    assert len(reason) <= 16


@pytest.mark.parametrize("error, reason", [
    (OSError(-2), "No DNS/network"),
    (OSError(113), "No DNS/network"),
    (OSError(110), "No reply"),
    (OSError(104), "No reply"),
    (OSError(), "No reply"),
    (OSError(-30592, "MBEDTLS_ERR_SSL_FATAL_ALERT_MESSAGE"), "TLS error"),
    (IndexError("No children setup in BabyBuddy"), "No children"),
    (KeyError("results"), "Bad response"),
    (MemoryError(), "Internal error"),
])
def test_exception_reasons(error, reason):
    assert scout.error_reason(error) == reason
    assert len(reason) <= 16


def test_html_is_never_loaded_whole():
    class HtmlResponse:
        status_code = 200
        headers = {"Content-Type": "text/html;charset=UTF-8"}
        raw = io.BytesIO(ACCESS_PAGE + b"x" * 67000)

        @property
        def content(self):
            raise MemoryError("67 KB does not fit a fragmented heap")

    with pytest.raises(scout.ApiError) as caught:
        scout._parse_json_response(HtmlResponse(), "http://x/")

    assert scout.error_reason(caught.value) == "Access blocked"
    assert HtmlResponse.raw.tell() == 1024


def test_connect_keeps_the_real_reason(monkeypatch):
    def blocked(*args, **kwargs):
        return scout._parse_json_response(Response(200, ACCESS_PAGE), "http://x/")

    monkeypatch.setattr(scout, "send_api_request", blocked)

    with pytest.raises(OSError) as caught:
        scout.connect_to_baby_buddy("http://x/", retries=1, delay=0)

    assert scout.error_reason(caught.value) == "Access blocked"
