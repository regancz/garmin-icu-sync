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

    for section, key in REQUIRED_KEYS:
        value = config.get(section, {}).get(key) if isinstance(config.get(section), dict) else None
        if not value:
            raise ConfigError(f"配置缺少或为空: {section}.{key}")

    if "sync" not in config:
        config["sync"] = {"days": 7}
    return config
