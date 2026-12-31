import pytest

from src.igp_writer import (
    LIST_URL,
    LOGIN_URL,
    SIGNED_URL,
    UPLOAD_URL,
    IgpError,
    IgpWriter,
    sniff_extension,
)

FIT_HEAD = b"\x0e\x00\x00\x00\x00\x00\x00\x00.FIT"


class FakeResponse:
    def __init__(self, status_code=200, data=None, text=""):
        self.status_code = status_code
        self._data = data
        self.text = text

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


class FakeSession:
    """按 URL 路由的假 session，记录全部调用。"""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def _respond(self, method, url, kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        handler = self.routes[url]
        return handler(**kwargs) if callable(handler) else handler

    def get(self, url, **kwargs):
        return self._respond("GET", url, kwargs)

    def post(self, url, **kwargs):
        return self._respond("POST", url, kwargs)

    def put(self, url, **kwargs):
        return self._respond("PUT", url, kwargs)


def _ok(data):
    return FakeResponse(200, data)


def _writer(session, access_token="tok"):
    return IgpWriter("u1", "pw", access_token=access_token, session=session)


def test_sniff_extension_detects_formats():
    assert sniff_extension(FIT_HEAD + b"\x00" * 64) == ".fit"
    assert sniff_extension(b"<TrainingCenterDatabase></TrainingCenterDatabase>") == ".tcx"
    assert sniff_extension(b'<?xml version="1.0"?><gpx></gpx>') == ".gpx"
    assert sniff_extension(b"unknown bytes") == ".fit"


def test_constructor_reuses_valid_token():
    session = FakeSession({LIST_URL: _ok({"code": 0})})
    writer = _writer(session)
    assert writer.access_token == "tok"
    assert [c["method"] for c in session.calls] == ["GET"]


def test_constructor_logs_in_when_token_rejected():
    session = FakeSession(
        {
            LIST_URL: FakeResponse(401, {}),
            LOGIN_URL: _ok({"code": 0, "data": {"access_token": "fresh"}}),
        }
    )
    writer = _writer(session)
    assert writer.access_token == "fresh"
    login_call = session.calls[-1]
    assert login_call["json"] == {"username": "u1", "password": "pw", "appId": "igpsport-web"}


def test_login_rejected_raises_igp_error():
    session = FakeSession(
        {
            LIST_URL: FakeResponse(401, {}),
            LOGIN_URL: _ok({"code": 1001, "message": "账号或密码错误"}),
        }
    )
    with pytest.raises(IgpError, match="账号或密码错误"):
        _writer(session)


def _upload_session(notify=_ok({"code": 0, "data": None}), put_status=200):
    return FakeSession(
        {
            LIST_URL: _ok({"code": 0}),
            SIGNED_URL: _ok({"code": 0, "data": {"signedUrl": "https://oss.example/x", "ossId": "oid-1"}}),
            "https://oss.example/x": FakeResponse(put_status, None, "denied"),
            UPLOAD_URL: notify,
        }
    )


def test_upload_file_signed_url_then_put_then_notify(tmp_path):
    path = tmp_path / "a.fit"
    payload = FIT_HEAD + b"\x00" * 2048
    path.write_bytes(payload)
    session = _upload_session()

    _writer(session).upload_file(str(path), "Ride_20261229_1.fit")

    signed_call = next(c for c in session.calls if c["url"] == SIGNED_URL)
    assert signed_call["params"] == {"fileExtension": ".fit"}
    put_call = next(c for c in session.calls if c["method"] == "PUT")
    assert put_call["data"] == payload
    assert "headers" not in put_call
    notify_call = next(c for c in session.calls if c["url"] == UPLOAD_URL)
    assert notify_call["json"] == {"fileName": "Ride_20261229_1.fit", "ossName": "oid-1"}


def test_upload_file_raises_when_put_rejected(tmp_path):
    path = tmp_path / "a.fit"
    path.write_bytes(FIT_HEAD + b"\x00" * 2048)
    session = _upload_session(put_status=403)
    with pytest.raises(IgpError, match="403"):
        _writer(session).upload_file(str(path), "a.fit")


def test_upload_file_raises_when_notify_rejects(tmp_path):
    path = tmp_path / "a.fit"
    path.write_bytes(FIT_HEAD + b"\x00" * 2048)
    session = _upload_session(notify=_ok({"code": 500, "message": "重复活动"}))
    with pytest.raises(IgpError, match="重复活动"):
        _writer(session).upload_file(str(path), "a.fit")


def test_find_by_marker_filters_rows_by_title():
    rows = [{"title": "Ride_20261229_25538815188"}, {"title": "Other"}]
    session = FakeSession({LIST_URL: _ok({"code": 0, "data": {"rows": rows}})})
    hits = _writer(session).find_by_marker("25538815188")
    assert hits == [rows[0]]
    assert session.calls[-1]["params"]["title"] == "25538815188"


def test_find_by_marker_returns_empty_on_http_error():
    session = FakeSession(
        {
            LIST_URL: FakeResponse(500, None, "boom"),
            LOGIN_URL: _ok({"code": 0, "data": {"access_token": "fresh"}}),
        }
    )
    assert _writer(session).find_by_marker("123") == []
