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


def test_xiaomi_section_is_optional(tmp_path):
    cfg = load_config(_write(tmp_path, VALID))
    assert "xiaomi" not in cfg


def test_xiaomi_missing_username_raises_config_error(tmp_path):
    bad = json.loads(json.dumps(VALID))
    bad["xiaomi"] = {"password": "pw"}
    with pytest.raises(ConfigError, match="xiaomi.username"):
        load_config(_write(tmp_path, bad))


def test_xiaomi_requires_token_or_password(tmp_path):
    bad = json.loads(json.dumps(VALID))
    bad["xiaomi"] = {"username": "u1"}
    with pytest.raises(ConfigError, match="token|password"):
        load_config(_write(tmp_path, bad))


def test_xiaomi_model_defaults_and_token_ok(tmp_path):
    data = json.loads(json.dumps(VALID))
    data["xiaomi"] = {
        "username": "u1",
        "token": {"userId": 1, "passToken": "t", "ssecurity": "s"},
    }
    cfg = load_config(_write(tmp_path, data))
    assert cfg["xiaomi"]["model"] == "yunmai.scales.ms103"


def test_update_xiaomi_token_persists(tmp_path):
    from src.config import update_xiaomi_token

    data = json.loads(json.dumps(VALID))
    data["xiaomi"] = {"username": "u1", "password": "pw"}
    path = _write(tmp_path, data)
    update_xiaomi_token(path, {"userId": 9, "passToken": "nt", "ssecurity": "ns"})
    saved = json.loads(open(path).read())
    assert saved["xiaomi"]["token"] == {"userId": 9, "passToken": "nt", "ssecurity": "ns"}
    assert saved["xiaomi"]["password"] == "pw"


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


def test_igpsport_section_is_optional(tmp_path):
    cfg = load_config(_write(tmp_path, VALID))
    assert "igpsport" not in cfg


def test_igpsport_requires_credentials_or_token(tmp_path):
    bad = json.loads(json.dumps(VALID))
    bad["igpsport"] = {"username": "u1"}
    with pytest.raises(ConfigError, match="igpsport"):
        load_config(_write(tmp_path, bad))


def test_igpsport_token_only_is_enough(tmp_path):
    data = json.loads(json.dumps(VALID))
    data["igpsport"] = {"access_token": "tok"}
    cfg = load_config(_write(tmp_path, data))
    assert cfg["igpsport"]["access_token"] == "tok"


def test_update_igp_token_persists(tmp_path):
    from src.config import update_igp_token

    data = json.loads(json.dumps(VALID))
    data["igpsport"] = {"username": "u1", "password": "pw"}
    path = _write(tmp_path, data)
    update_igp_token(path, "fresh")
    saved = json.loads(open(path).read())
    assert saved["igpsport"]["access_token"] == "fresh"
    assert saved["igpsport"]["password"] == "pw"


def test_strava_section_is_optional(tmp_path):
    cfg = load_config(_write(tmp_path, VALID))
    assert "strava" not in cfg


def test_strava_requires_cookie(tmp_path):
    bad = json.loads(json.dumps(VALID))
    bad["strava"] = {}
    with pytest.raises(ConfigError, match="strava.cookie"):
        load_config(_write(tmp_path, bad))


def test_mywhoosh_defaults_filled(tmp_path):
    data = json.loads(json.dumps(VALID))
    data["strava"] = {"cookie": "ck"}
    data["mywhoosh"] = {}
    cfg = load_config(_write(tmp_path, data))
    assert cfg["mywhoosh"] == {"keywords": ["mywhoosh"], "days": 7, "limit": 20}


def test_mywhoosh_rejects_bad_days(tmp_path):
    data = json.loads(json.dumps(VALID))
    data["mywhoosh"] = {"days": 0}
    with pytest.raises(ConfigError, match="mywhoosh.days"):
        load_config(_write(tmp_path, data))


def test_mywhoosh_rejects_bad_keywords(tmp_path):
    data = json.loads(json.dumps(VALID))
    data["mywhoosh"] = {"keywords": []}
    with pytest.raises(ConfigError, match="mywhoosh.keywords"):
        load_config(_write(tmp_path, data))


def test_update_strava_cookie_persists(tmp_path):
    from src.config import update_strava_cookie

    data = json.loads(json.dumps(VALID))
    data["strava"] = {"cookie": "old"}
    path = _write(tmp_path, data)
    update_strava_cookie(path, "rotated")
    saved = json.loads(open(path).read())
    assert saved["strava"]["cookie"] == "rotated"
    assert saved["garmin"] == VALID["garmin"]
