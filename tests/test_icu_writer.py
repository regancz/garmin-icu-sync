import pytest

from src.icu_writer import IcuError, IcuWriter, build_payload


def test_build_payload_keeps_all_three():
    metrics = {"respiration": 15.3, "readiness": 62, "avgSleepingHR": 52.5}
    assert build_payload(metrics) == {"respiration": 15.3, "readiness": 62, "avgSleepingHR": 52.5}


def test_build_payload_omits_missing_readiness():
    metrics = {"respiration": 15.3, "readiness": None, "avgSleepingHR": 52.5}
    assert build_payload(metrics) == {"respiration": 15.3, "avgSleepingHR": 52.5}


def test_build_payload_empty_when_all_none():
    metrics = {"respiration": None, "readiness": None, "avgSleepingHR": None}
    assert build_payload(metrics) == {}


def test_build_payload_keeps_weight_fields():
    metrics = {
        "respiration": None, "readiness": None, "avgSleepingHR": None,
        "weight": 71.0, "bodyFat": 15.5,
    }
    assert build_payload(metrics) == {"weight": 71.0, "bodyFat": 15.5}


def test_build_payload_ignores_unexpected_keys():
    metrics = {"respiration": 15.3, "stress": 5, "sleepSecs": 100}
    assert build_payload(metrics) == {"respiration": 15.3}


class FakeResponse:
    def __init__(self, status_code, data):
        self.status_code = status_code
        self._data = data

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def put(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if self.error is not None:
            raise self.error
        return self.response


def _writer(session):
    return IcuWriter(user_id="i1", api_key="k1", session=session)


def test_put_day_url_auth_and_body():
    session = FakeSession(response=FakeResponse(200, {"id": "2026-12-08"}))
    _writer(session).put_day("2026-12-08", {"readiness": 62})
    call = session.calls[0]
    assert call["url"] == "https://intervals.icu/api/v1/athlete/i1/wellness/2026-12-08"
    assert call["json"] == {"id": "2026-12-08", "readiness": 62}
    assert call["auth"] == ("API_KEY", "k1")
    assert call["timeout"] == 30


def test_put_day_returns_json():
    session = FakeSession(response=FakeResponse(200, {"id": "2026-12-08", "respiration": 15.0}))
    result = _writer(session).put_day("2026-12-08", {"respiration": 15.0})
    assert result == {"id": "2026-12-08", "respiration": 15.0}


def test_put_day_raises_icu_error_on_400():
    session = FakeSession(response=FakeResponse(400, {"error": "bad"}))
    with pytest.raises(IcuError):
        _writer(session).put_day("2026-12-08", {"readiness": 62})


def test_put_day_raises_icu_error_on_network_error():
    session = FakeSession(error=OSError("connection reset"))
    with pytest.raises(IcuError):
        _writer(session).put_day("2026-12-08", {"readiness": 62})


class FakeRawResponse:
    """json() 不可用、只有裸文本的响应（如网关 HTML 错误页）。"""

    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text

    def json(self):
        raise ValueError("Expecting value")


def test_put_day_error_includes_status_and_body_for_non_json():
    session = FakeSession(response=FakeRawResponse(500, "Internal Server Error"))
    with pytest.raises(IcuError) as exc:
        _writer(session).put_day("2026-12-08", {"readiness": 62})
    assert "500" in str(exc.value)
    assert "Internal Server Error" in str(exc.value)


def test_put_day_auth_error_hint_by_status_code():
    session = FakeSession(response=FakeResponse(401, {"error": "unauthorized"}))
    with pytest.raises(IcuError) as exc:
        _writer(session).put_day("2026-12-08", {"readiness": 62})
    assert "api_key" in str(exc.value)


def test_put_day_rate_limit_hint_by_status_code():
    session = FakeSession(response=FakeResponse(429, {"error": "slow down"}))
    with pytest.raises(IcuError) as exc:
        _writer(session).put_day("2026-12-08", {"readiness": 62})
    assert "限流" in str(exc.value)


def test_put_day_success_with_empty_body_returns_dict():
    session = FakeSession(response=FakeRawResponse(200, ""))
    assert _writer(session).put_day("2026-12-08", {"readiness": 62}) == {}
