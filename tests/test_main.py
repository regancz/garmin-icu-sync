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
