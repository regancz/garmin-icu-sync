import datetime
import json

import pytest

from src import main as main_mod

VALID = {
    "garmin": {"email": "a@b.c", "password": "pw", "domain": "COM"},
    "intervals_icu": {"user_id": "i1", "api_key": "k1"},
    "sync": {"days": 7},
}

OK_REPORT = {
    "processed": ["2026-12-08"],
    "written": ["2026-12-08"],
    "skipped": [],
    "errors": [],
    "payloads": {"2026-12-08": {"respiration": 12.5}},
}


class FakeGarmin:
    instances = []

    def __init__(self, email, password, is_cn=False):
        self.email = email
        self.password = password
        self.is_cn = is_cn
        FakeGarmin.instances.append(self)

    def login(self):
        return True


class LoginFailGarmin(FakeGarmin):
    def login(self):
        raise RuntimeError("login failed")


def _config(tmp_path, domain="COM", days=7):
    cfg = json.loads(json.dumps(VALID))
    cfg["garmin"]["domain"] = domain
    cfg["sync"] = {"days": days}
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg))
    return str(p)


def _patch(monkeypatch, report=None, garmin_cls=FakeGarmin):
    calls = {}

    def fake_run_sync(reader, writer, days, today=None, dry_run=False):
        calls.update({"reader": reader, "writer": writer, "days": days, "today": today, "dry_run": dry_run})
        return dict(OK_REPORT) if report is None else report

    monkeypatch.setattr(main_mod, "Garmin", garmin_cls)
    monkeypatch.setattr(main_mod, "GarminReader", lambda client: ("reader", client))
    monkeypatch.setattr(main_mod, "IcuWriter", lambda user_id, api_key: ("writer", user_id, api_key))
    monkeypatch.setattr(main_mod, "run_sync", fake_run_sync)
    return calls


def test_main_returns_0_on_success(tmp_path, monkeypatch, capsys):
    calls = _patch(monkeypatch)
    cfg = _config(tmp_path)
    assert main_mod.main(["--config", cfg]) == 0
    assert calls["days"] == 7
    assert "written" in capsys.readouterr().out


def test_main_dry_run_flag_passes_through(tmp_path, monkeypatch):
    calls = _patch(monkeypatch)
    assert main_mod.main(["--config", _config(tmp_path), "--dry-run"]) == 0
    assert calls["dry_run"] is True


def test_main_dry_run_prints_payloads(tmp_path, monkeypatch, capsys):
    _patch(monkeypatch)
    assert main_mod.main(["--config", _config(tmp_path), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "2026-12-08" in out
    assert "respiration" in out


def test_main_days_flag_overrides_config(tmp_path, monkeypatch):
    calls = _patch(monkeypatch)
    assert main_mod.main(["--config", _config(tmp_path), "--days", "3"]) == 0
    assert calls["days"] == 3


def test_main_rejects_days_below_one(tmp_path, monkeypatch, capsys):
    _patch(monkeypatch)
    assert main_mod.main(["--config", _config(tmp_path), "--days", "0"]) == 1
    assert "days" in capsys.readouterr().err


def test_main_returns_1_on_config_error(tmp_path, monkeypatch, capsys):
    _patch(monkeypatch)
    assert main_mod.main(["--config", str(tmp_path / "nope.json")]) == 1
    assert capsys.readouterr().err


def test_main_returns_1_on_login_error(tmp_path, monkeypatch, capsys):
    _patch(monkeypatch, garmin_cls=LoginFailGarmin)
    assert main_mod.main(["--config", _config(tmp_path)]) == 1
    assert capsys.readouterr().err


def test_main_returns_1_when_errors_in_report(tmp_path, monkeypatch):
    report = dict(OK_REPORT, errors=[{"date": "2026-12-07", "error": "boom"}])
    _patch(monkeypatch, report=report)
    assert main_mod.main(["--config", _config(tmp_path)]) == 1


def test_main_wiring_sets_is_cn_from_domain(tmp_path, monkeypatch):
    FakeGarmin.instances = []
    _patch(monkeypatch)
    main_mod.main(["--config", _config(tmp_path, domain="CN")])
    main_mod.main(["--config", _config(tmp_path, domain="COM")])
    assert FakeGarmin.instances[0].is_cn is True
    assert FakeGarmin.instances[1].is_cn is False


WEIGHT_OK = {"fetched": 1, "pushed": ["2020-01-02 07:35:04"], "skipped": [], "errors": []}


def _patch_weight(monkeypatch, order, report=None):
    def fake_run_weight_step(config, garmin_client, dry_run=False, config_path=None):
        order.append("weight")
        return dict(WEIGHT_OK) if report is None else report

    def fake_run_sync(reader, writer, days, today=None, dry_run=False):
        order.append("icu")
        return dict(OK_REPORT)

    monkeypatch.setattr(main_mod, "run_weight_step", fake_run_weight_step)
    monkeypatch.setattr(main_mod, "run_sync", fake_run_sync)


def _config_with_xiaomi(tmp_path):
    cfg = json.loads(json.dumps(VALID))
    cfg["xiaomi"] = {"username": "u1", "password": "pw"}
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg))
    return str(p)


def test_main_xiaomi_sync_runs_weight_step_before_icu(tmp_path, monkeypatch):
    order = []
    _patch(monkeypatch)
    _patch_weight(monkeypatch, order)
    assert main_mod.main(["--config", _config_with_xiaomi(tmp_path), "--xiaomi-sync"]) == 0
    assert order == ["weight", "icu"]


def test_main_without_xiaomi_flag_skips_weight_step(tmp_path, monkeypatch):
    order = []
    _patch(monkeypatch)
    _patch_weight(monkeypatch, order)
    assert main_mod.main(["--config", _config_with_xiaomi(tmp_path)]) == 0
    assert order == ["icu"]


def test_main_xiaomi_sync_errors_exit_1(tmp_path, monkeypatch):
    order = []
    _patch(monkeypatch)
    report = dict(WEIGHT_OK, errors=[{"record": "r", "error": "boom"}])
    _patch_weight(monkeypatch, order, report=report)
    assert main_mod.main(["--config", _config_with_xiaomi(tmp_path), "--xiaomi-sync"]) == 1
    assert order == ["weight", "icu"]


def test_main_xiaomi_flag_without_config_exits_1(tmp_path, monkeypatch):
    order = []
    _patch(monkeypatch)
    _patch_weight(monkeypatch, order)
    assert main_mod.main(["--config", _config(tmp_path), "--xiaomi-sync"]) == 1
    assert order == []


IGP_OK = {
    "processed": ["1"],
    "uploaded": ["1"],
    "skipped": [],
    "errors": [],
    "gap_days": ["2026-12-29"],
    "remaining": 0,
    "igp_total": 10,
    "garmin_total": 1,
}


class FakeIgpWriter:
    def __init__(self, username, password, access_token=None, session=None):
        self.username = username
        self.password = password
        self.access_token = access_token or "tok"


def _config_with_igpsport(tmp_path, **extra):
    cfg = json.loads(json.dumps(VALID))
    cfg["igpsport"] = {"username": "u1", "password": "pw", **extra}
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg))
    return str(p)


def _patch_igp(monkeypatch, report=None):
    calls = {}

    def fake_run_igp_sync(client, writer, after=None, limit=20, dry_run=False):
        calls.update({"after": after, "limit": limit, "dry_run": dry_run})
        return dict(IGP_OK) if report is None else report

    monkeypatch.setattr(main_mod, "IgpWriter", FakeIgpWriter)
    monkeypatch.setattr(main_mod, "run_igp_sync", fake_run_igp_sync)
    return calls


def test_main_igp_flag_without_config_exits_1(tmp_path, monkeypatch, capsys):
    _patch(monkeypatch)
    _patch_igp(monkeypatch)
    assert main_mod.main(["--config", _config(tmp_path), "--igp-sync"]) == 1
    assert "igpsport" in capsys.readouterr().err


def test_main_igp_sync_uses_config_after_and_limit(tmp_path, monkeypatch):
    _patch(monkeypatch)
    calls = _patch_igp(monkeypatch)
    cfg = _config_with_igpsport(tmp_path, after="2026-07-01", limit=5)
    assert main_mod.main(["--config", cfg, "--igp-sync"]) == 0
    assert calls["after"] == datetime.date(2026, 7, 1)
    assert calls["limit"] == 5


def test_main_igp_flags_override_config(tmp_path, monkeypatch):
    _patch(monkeypatch)
    calls = _patch_igp(monkeypatch)
    cfg = _config_with_igpsport(tmp_path, after="2026-07-01", limit=5)
    argv = ["--config", cfg, "--igp-sync", "--igp-after", "2026-08-01", "--igp-limit", "2"]
    assert main_mod.main(argv) == 0
    assert calls["after"] == datetime.date(2026, 8, 1)
    assert calls["limit"] == 2


def test_main_igp_sync_rejects_bad_after(tmp_path, monkeypatch, capsys):
    _patch(monkeypatch)
    _patch_igp(monkeypatch)
    argv = ["--config", _config_with_igpsport(tmp_path), "--igp-sync", "--igp-after", "2026/07/01"]
    assert main_mod.main(argv) == 1
    assert "YYYY-MM-DD" in capsys.readouterr().err


def test_main_igp_sync_errors_exit_1(tmp_path, monkeypatch):
    _patch(monkeypatch)
    report = dict(IGP_OK, uploaded=[], errors=[{"activity": "1", "error": "boom"}])
    _patch_igp(monkeypatch, report=report)
    assert main_mod.main(["--config", _config_with_igpsport(tmp_path), "--igp-sync"]) == 1


MW_OK = {
    "processed": ["1"],
    "uploaded": ["1"],
    "skipped": [],
    "errors": [],
    "renamed": ["1"],
    "candidates": ["1"],
    "remaining": 0,
}


class FakeStravaWeb:
    instances = []

    def __init__(self, cookie):
        self.cookie = cookie
        FakeStravaWeb.instances.append(self)


def _config_with_strava(tmp_path, **mywhoosh):
    cfg = json.loads(json.dumps(VALID))
    cfg["strava"] = {"cookie": "ck"}
    if mywhoosh:
        cfg["mywhoosh"] = mywhoosh
    p = tmp_path / "config.json"
    p.write_text(json.dumps(cfg))
    return str(p)


def _patch_mywhoosh(monkeypatch, report=None, rotate_cookie=None):
    calls = {}

    def fake_run(strava, client, days=7, limit=20, dry_run=False, keywords=None, **kwargs):
        calls.update({"days": days, "limit": limit, "dry_run": dry_run, "keywords": keywords})
        if rotate_cookie:
            strava.cookie = rotate_cookie
        return dict(MW_OK) if report is None else report

    monkeypatch.setattr(main_mod, "StravaWeb", FakeStravaWeb)
    monkeypatch.setattr(main_mod, "run_mywhoosh_sync", fake_run)
    return calls


def test_main_mywhoosh_flag_without_config_exits_1(tmp_path, monkeypatch, capsys):
    _patch(monkeypatch)
    _patch_mywhoosh(monkeypatch)
    assert main_mod.main(["--config", _config(tmp_path), "--mywhoosh-sync"]) == 1
    assert "strava" in capsys.readouterr().err


def test_main_mywhoosh_sync_uses_config_defaults(tmp_path, monkeypatch):
    _patch(monkeypatch)
    calls = _patch_mywhoosh(monkeypatch)
    assert main_mod.main(["--config", _config_with_strava(tmp_path), "--mywhoosh-sync"]) == 0
    assert calls == {"days": 7, "limit": 20, "dry_run": False, "keywords": None}


def test_main_mywhoosh_flags_override_config(tmp_path, monkeypatch):
    _patch(monkeypatch)
    calls = _patch_mywhoosh(monkeypatch)
    cfg = _config_with_strava(tmp_path, days=30, limit=5, keywords=["mywhoosh"])
    argv = ["--config", cfg, "--mywhoosh-sync", "--mywhoosh-days", "3", "--dry-run"]
    assert main_mod.main(argv) == 0
    assert calls == {"days": 3, "limit": 5, "dry_run": True, "keywords": ["mywhoosh"]}


def test_main_mywhoosh_sync_errors_exit_1(tmp_path, monkeypatch):
    _patch(monkeypatch)
    report = dict(MW_OK, uploaded=[], errors=[{"activity": "1", "error": "boom"}])
    _patch_mywhoosh(monkeypatch, report=report)
    assert main_mod.main(["--config", _config_with_strava(tmp_path), "--mywhoosh-sync"]) == 1


def test_main_mywhoosh_dry_run_prints_would_import(tmp_path, monkeypatch, capsys):
    _patch(monkeypatch)
    _patch_mywhoosh(monkeypatch)
    assert main_mod.main(["--config", _config_with_strava(tmp_path), "--mywhoosh-sync", "--dry-run"]) == 0
    assert "would import 1" in capsys.readouterr().out


def test_main_mywhoosh_persists_rotated_cookie(tmp_path, monkeypatch):
    import json as _json

    _patch(monkeypatch)
    _patch_mywhoosh(monkeypatch, rotate_cookie="rotated")
    cfg = _config_with_strava(tmp_path)
    assert main_mod.main(["--config", cfg, "--mywhoosh-sync"]) == 0
    assert _json.loads(open(cfg).read())["strava"]["cookie"] == "rotated"
