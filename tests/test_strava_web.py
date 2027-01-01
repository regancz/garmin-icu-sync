"""Strava 网页 cookie 通道：列表分页、设备名解析、原始 FIT 下载、cookie 失效判定。"""

import pytest

from src import strava_web
from src.strava_web import StravaWeb, StravaWebError

FIT_BYTES = b"\x0e\x00\x00\x00\x00\x00\x00\x00.FIT" + b"\x00" * 2048
DEVICE_HTML = (
    "<div class='section device-section'><div class='row'>"
    "<div class='device spans8'> MyWhoosh </div>"
    "<div class='gear spans8'>Bike</div></div></div>"
)


class FakeResponse:
    def __init__(self, status_code=200, text="", json_data=None, content=b"", headers=None, url=""):
        self.status_code = status_code
        self.text = text
        self._json = json_data
        self.content = content
        self.headers = headers or {}
        self.url = url

    def json(self):
        if self._json is None:
            raise ValueError("not json")
        return self._json


class FakeJar:
    def __init__(self, value=None):
        self.value = value

    def get(self, name, domain=None):
        return self.value


class FakeSession:
    def __init__(self, handler, cookie=None):
        self.handler = handler
        self.calls = []
        self.cookies = FakeJar(cookie)

    def get(self, url, timeout=None, params=None, headers=None, **kwargs):
        self.calls.append({"url": url, "params": params, "headers": headers})
        return self.handler(url, params)


def _model(activity_id, name="MyWhoosh Ride", start=1798749606, elapsed=2298, moving=2298):
    return {
        "id": activity_id,
        "id_str": str(activity_id),
        "name": name,
        "sport_type": "VirtualRide",
        "start_date_local_raw": start,
        "elapsed_time_raw": elapsed,
        "moving_time_raw": moving,
        "distance_raw": 23396.5,
    }


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(strava_web.time, "sleep", lambda *_: None)


def test_empty_cookie_rejected():
    with pytest.raises(StravaWebError, match="cookie"):
        StravaWeb("   ", session=FakeSession(lambda *_: None))


def test_list_activities_normalizes_and_paginates():
    pages = {
        1: {"models": [_model(i) for i in range(20)], "total": 25},
        2: {"models": [_model(i) for i in range(20, 25)], "total": 25},
    }

    def handler(url, params):
        return FakeResponse(json_data=pages[params["page"]])

    web = StravaWeb("ck", session=FakeSession(handler))
    got = web.list_activities()
    assert [a["id"] for a in got] == [str(i) for i in range(25)]
    assert got[0]["start_ts"] == 1798749606.0
    assert got[0]["moving"] == 2298.0
    assert got[0]["sport_type"] == "VirtualRide"


def test_list_activities_stops_at_since():
    def handler(url, params):
        models = [_model(3, start=300), _model(2, start=200), _model(1, start=100)]
        return FakeResponse(json_data={"models": models, "total": 3})

    web = StravaWeb("ck", session=FakeSession(handler))
    got = web.list_activities(since=150)
    assert [a["id"] for a in got] == ["3", "2"]


def test_list_activities_non_json_means_cookie_expired():
    web = StravaWeb("ck", session=FakeSession(lambda url, params: FakeResponse(text="<html>login</html>")))
    with pytest.raises(StravaWebError, match="cookie"):
        web.list_activities()


def test_list_activities_401_means_cookie_expired():
    web = StravaWeb("ck", session=FakeSession(lambda url, params: FakeResponse(status_code=401)))
    with pytest.raises(StravaWebError, match="cookie"):
        web.list_activities()


def test_list_activities_retries_on_429_then_succeeds():
    state = {"n": 0}

    def handler(url, params):
        state["n"] += 1
        if state["n"] == 1:
            return FakeResponse(status_code=429)
        return FakeResponse(json_data={"models": [_model(1)], "total": 1})

    web = StravaWeb("ck", session=FakeSession(handler))
    assert [a["id"] for a in web.list_activities()] == ["1"]
    assert state["n"] == 2


def test_device_name_parsed_from_activity_page():
    web = StravaWeb("ck", session=FakeSession(lambda url, params: FakeResponse(text=DEVICE_HTML)))
    assert web.device_name("123") == "MyWhoosh"


def test_device_name_none_when_section_missing():
    web = StravaWeb("ck", session=FakeSession(lambda url, params: FakeResponse(text="<html></html>")))
    assert web.device_name("123") is None


def test_device_name_raises_when_redirected_to_login():
    web = StravaWeb(
        "ck",
        session=FakeSession(lambda url, params: FakeResponse(text="", url="https://www.strava.com/login")),
    )
    with pytest.raises(StravaWebError, match="cookie"):
        web.device_name("123")


def test_download_original_returns_filename_and_bytes():
    headers = {"content-disposition": 'attachment; filename="MyWhoosh_Community_Ride_.fit"'}
    web = StravaWeb(
        "ck",
        session=FakeSession(lambda url, params: FakeResponse(content=FIT_BYTES, headers=headers)),
    )
    name, data = web.download_original("123")
    assert name == "MyWhoosh_Community_Ride_.fit"
    assert data == FIT_BYTES


def test_download_original_rejects_non_fit_payload():
    web = StravaWeb("ck", session=FakeSession(lambda url, params: FakeResponse(content=b"<html>" + b"0" * 4096)))
    with pytest.raises(StravaWebError, match="FIT"):
        web.download_original("123")


def test_download_original_raises_on_http_error():
    web = StravaWeb("ck", session=FakeSession(lambda url, params: FakeResponse(status_code=404)))
    with pytest.raises(StravaWebError, match="404"):
        web.download_original("123")


def test_cookie_property_prefers_rotated_value():
    session = FakeSession(lambda url, params: FakeResponse(text=DEVICE_HTML), cookie="rotated")
    web = StravaWeb("original", session=session)
    assert web.cookie == "rotated"


def test_cookie_property_falls_back_to_initial_value():
    web = StravaWeb("original", session=FakeSession(lambda url, params: FakeResponse()))
    assert web.cookie == "original"


def test_list_activities_skips_non_numeric_ids():
    models = [_model(1), {**_model(2), "id": "../../etc/passwd"}, {**_model(3), "id": "abc"}]
    web = StravaWeb(
        "ck",
        session=FakeSession(lambda url, params: FakeResponse(json_data={"models": models, "total": 3})),
    )
    assert [a["id"] for a in web.list_activities()] == ["1"]


def test_device_name_rejects_non_numeric_id():
    web = StravaWeb("ck", session=FakeSession(lambda url, params: FakeResponse(text=DEVICE_HTML)))
    with pytest.raises(StravaWebError, match="activity id"):
        web.device_name("../../etc/passwd")


def test_download_original_rejects_non_numeric_id():
    web = StravaWeb("ck", session=FakeSession(lambda url, params: FakeResponse(content=FIT_BYTES)))
    with pytest.raises(StravaWebError, match="activity id"):
        web.download_original("1/../../x")


def test_cookie_property_falls_back_to_name_only_lookup():
    class DomainStrictJar:
        def get(self, name, domain=None):
            return None if domain else "rotated"

    session = FakeSession(lambda url, params: FakeResponse())
    session.cookies = DomainStrictJar()
    web = StravaWeb("original", session=session)
    assert web.cookie == "rotated"
