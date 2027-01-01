import json
import os


class ConfigError(ValueError):
    """配置文件缺失或字段不合法。"""


REQUIRED_KEYS = (
    ("garmin", "email"),
    ("garmin", "password"),
    ("garmin", "domain"),
    ("intervals_icu", "user_id"),
    ("intervals_icu", "api_key"),
)


def load_config(path: str) -> dict:
    if not os.path.exists(path):
        raise ConfigError(f"配置文件不存在: {path}")
    try:
        with open(path, encoding="utf-8") as f:
            config = json.load(f)
    except json.JSONDecodeError as e:
        raise ConfigError(f"配置文件不是合法 JSON: {e}") from e

    if not isinstance(config, dict):
        raise ConfigError("配置必须是 JSON 对象")

    for section, key in REQUIRED_KEYS:
        value = config.get(section, {}).get(key) if isinstance(config.get(section), dict) else None
        if not value:
            raise ConfigError(f"配置缺少或为空: {section}.{key}")

    sync = config.get("sync")
    if sync is None:
        sync = {}
    if not isinstance(sync, dict):
        raise ConfigError("配置非法: sync 必须是对象")
    days = sync.get("days", 7)
    if isinstance(days, bool) or not isinstance(days, int) or days < 1:
        raise ConfigError("配置非法: sync.days 必须是 >= 1 的整数")
    config["sync"] = {"days": days}

    xiaomi = config.get("xiaomi")
    if xiaomi is not None:
        if not isinstance(xiaomi, dict):
            raise ConfigError("配置非法: xiaomi 必须是对象")
        if not xiaomi.get("username"):
            raise ConfigError("配置缺少或为空: xiaomi.username")
        token = xiaomi.get("token") or {}
        has_token = bool(token.get("userId") and token.get("passToken"))
        if not has_token and not xiaomi.get("password"):
            raise ConfigError("配置缺少 xiaomi.token 或 xiaomi.password")
        xiaomi.setdefault("model", "yunmai.scales.ms103")

    igpsport = config.get("igpsport")
    if igpsport is not None:
        if not isinstance(igpsport, dict):
            raise ConfigError("配置非法: igpsport 必须是对象")
        has_token = bool(igpsport.get("access_token"))
        if not has_token and not (igpsport.get("username") and igpsport.get("password")):
            raise ConfigError("配置缺少 igpsport.username/password 或 igpsport.access_token")

    strava = config.get("strava")
    if strava is not None:
        if not isinstance(strava, dict):
            raise ConfigError("配置非法: strava 必须是对象")
        if not strava.get("cookie"):
            raise ConfigError("配置缺少或为空: strava.cookie")

    mywhoosh = config.get("mywhoosh")
    if mywhoosh is not None:
        if not isinstance(mywhoosh, dict):
            raise ConfigError("配置非法: mywhoosh 必须是对象")
        keywords = mywhoosh.get("keywords", ["mywhoosh"])
        if not isinstance(keywords, list) or not keywords or not all(
            isinstance(keyword, str) and keyword for keyword in keywords
        ):
            raise ConfigError("配置非法: mywhoosh.keywords 必须是非空字符串数组")
        mywhoosh["keywords"] = keywords
        for key, default in (("days", 7), ("limit", 20)):
            value = mywhoosh.get(key, default)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ConfigError(f"配置非法: mywhoosh.{key} 必须是 >= 1 的整数")
            mywhoosh[key] = value

    return config


def update_xiaomi_token(path: str, token: dict) -> None:
    """把刷新后的 token 写回 config.json（其余字段保持不变）。"""
    with open(path, encoding="utf-8") as f:
        config = json.load(f)
    config.setdefault("xiaomi", {})["token"] = token
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


def update_igp_token(path: str, token: str) -> None:
    """把刷新后的 iGPSPORT token 写回 config.json（其余字段保持不变）。"""
    with open(path, encoding="utf-8") as f:
        config = json.load(f)
    config.setdefault("igpsport", {})["access_token"] = token
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


def update_strava_cookie(path: str, cookie: str) -> None:
    """把轮换后的 Strava cookie 写回 config.json（其余字段保持不变）。"""
    with open(path, encoding="utf-8") as f:
        config = json.load(f)
    config.setdefault("strava", {})["cookie"] = cookie
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
