import json

import pytest

from src.config import load_config, ConfigError

VALID = {
    "garmin": {"email": "a@b.c", "password": "pw", "domain": "COM"},
    "intervals_icu": {"user_id": "i1", "api_key": "k1"},
    "sync": {"days": 7},
}


def _write(tmp_path, data):
    p = tmp_path / "config.json"
    p.write_text(json.dumps(data))
    return str(p)


def test_load_config_returns_validated_shape(tmp_path):
    cfg = load_config(_write(tmp_path, VALID))
    assert cfg == VALID
    assert cfg["sync"]["days"] == 7


def test_days_defaults_to_7_when_sync_missing(tmp_path):
    no_sync = {k: v for k, v in VALID.items() if k != "sync"}
    cfg = load_config(_write(tmp_path, no_sync))
    assert cfg["sync"] == {"days": 7}


def test_days_defaults_to_7_when_key_missing(tmp_path):
    bad = json.loads(json.dumps(VALID))
    bad["sync"] = {}
    cfg = load_config(_write(tmp_path, bad))
    assert cfg["sync"] == {"days": 7}


def test_sync_days_zero_raises_config_error(tmp_path):
    bad = json.loads(json.dumps(VALID))
    bad["sync"] = {"days": 0}
    with pytest.raises(ConfigError, match="days"):
        load_config(_write(tmp_path, bad))


def test_sync_days_non_int_raises_config_error(tmp_path):
    bad = json.loads(json.dumps(VALID))
    bad["sync"] = {"days": "x"}
    with pytest.raises(ConfigError, match="days"):
        load_config(_write(tmp_path, bad))


def test_top_level_not_object_raises_config_error(tmp_path):
    p = tmp_path / "config.json"
    p.write_text("[1, 2]")
    with pytest.raises(ConfigError):
        load_config(str(p))


def test_missing_file_raises_config_error(tmp_path):
    with pytest.raises(ConfigError):
        load_config(str(tmp_path / "nope.json"))


def test_missing_api_key_raises_config_error(tmp_path):
    bad = json.loads(json.dumps(VALID))
    bad["intervals_icu"]["api_key"] = ""
    with pytest.raises(ConfigError, match="api_key"):
        load_config(_write(tmp_path, bad))


def test_missing_garmin_email_raises_config_error(tmp_path):
    bad = json.loads(json.dumps(VALID))
    del bad["garmin"]["email"]
    with pytest.raises(ConfigError, match="email"):
        load_config(_write(tmp_path, bad))
