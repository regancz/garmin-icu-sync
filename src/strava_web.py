"""Strava 网页通道（cookie）：列活动、读设备名、下载原始 FIT。

与 zwift-offline 的 free_strava.py / scripts/strava_segments.py 同一套链路：浏览器登录
strava.com 后取 `_strava4_session` cookie，网页接口只带这个 cookie 即可，不需要 Strava
API 应用与 token。原始 FIT 只能走网页 `export_original`，API v3 不提供。
"""

import re
import time

import requests

BASE_URL = "https://www.strava.com"
ACTIVITIES_URL = f"{BASE_URL}/athlete/training_activities"
ACTIVITY_URL = f"{BASE_URL}/activities/%s"
EXPORT_URL = f"{BASE_URL}/activities/%s/export_original"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
)
XHR_HEADERS = {"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}
PAGE_SIZE = 20
DEVICE_RE = re.compile(r"class=['\"]device spans8['\"]\s*>\s*([^<]+?)\s*<")
FILENAME_RE = re.compile(r'filename="([^"]+)"')
ACTIVITY_ID_RE = re.compile(r"\A[0-9]+\Z")
FIT_MAGIC = b".FIT"
MIN_FILE_BYTES = 1024
COOKIE_NAME = "_strava4_session"
COOKIE_DOMAIN = ".strava.com"
COOKIE_EXPIRED_HINT = "Strava cookie 已失效，重新在浏览器登录 strava.com 后取 _strava4_session"


class StravaWebError(Exception):
    """Strava 网页接口调用失败或 cookie 失效。"""


def valid_activity_id(value) -> str | None:
    """Strava 的 activity id 只会是数字；非数字一律拒绝（activity id 会进 URL 和落盘文件名）。"""
    text = str(value)
    return text if ACTIVITY_ID_RE.match(text) else None


def _normalize(model) -> dict | None:
    if not isinstance(model, dict):
        return None
    activity_id = valid_activity_id(model.get("id") or model.get("id_str") or "")
    if activity_id is None:
        return None

    def _number(key):
        value = model.get(key)
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    return {
        "id": activity_id,
        "name": model.get("name") or "",
        "sport_type": model.get("sport_type") or model.get("type") or "",
        "start_ts": _number("start_date_local_raw"),
        "elapsed": _number("elapsed_time_raw"),
        "moving": _number("moving_time_raw"),
        "distance": _number("distance_raw"),
    }


class StravaWeb:
    """带 `_strava4_session` cookie 的 Strava 网页会话。"""

    def __init__(self, cookie: str, session=None, sleep_sec: float = 0.4):
        self._cookie = (cookie or "").strip()
        if not self._cookie:
            raise StravaWebError("Strava cookie 未配置")
        if session is None:
            session = requests.Session()
            session.headers["User-Agent"] = USER_AGENT
            session.cookies.set(COOKIE_NAME, self._cookie, domain=COOKIE_DOMAIN, path="/")
        self.session = session
        self.sleep_sec = sleep_sec

    @property
    def cookie(self) -> str:
        """当前 cookie；Strava 轮换后与构造时的值不同，调用方需回写。"""
        jar = getattr(self.session, "cookies", None)
        if jar is not None:
            for lookup in ({"domain": COOKIE_DOMAIN}, {}):
                try:
                    current = jar.get(COOKIE_NAME, **lookup)
                except Exception:
                    current = None
                if current:
                    return current
        return self._cookie

    @staticmethod
    def _require_activity_id(activity_id) -> str:
        valid = valid_activity_id(activity_id)
        if valid is None:
            raise StravaWebError(f"非法 activity id: {activity_id!r}")
        return valid

    def _get(self, url: str, timeout: int = 30, **kwargs):
        try:
            return self.session.get(url, timeout=timeout, **kwargs)
        except requests.RequestException as e:
            raise StravaWebError(f"Strava 请求失败: {e}") from e

    @staticmethod
    def _check_auth(response) -> None:
        status = getattr(response, "status_code", None)
        if status in (401, 403) or "/login" in (getattr(response, "url", "") or ""):
            raise StravaWebError(COOKIE_EXPIRED_HINT)

    def _get_json(self, url: str, tries: int = 3, **kwargs):
        for attempt in range(tries):
            response = self._get(url, **kwargs)
            if response.status_code == 429:
                time.sleep(30 * (attempt + 1))
                continue
            self._check_auth(response)
            if response.status_code != 200:
                raise StravaWebError(f"Strava 接口失败 HTTP {response.status_code}: {url}")
            try:
                return response.json()
            except ValueError as e:
                raise StravaWebError(f"{COOKIE_EXPIRED_HINT}（{url} 返回非 JSON）") from e
        raise StravaWebError("Strava 限流重试失败")

    def list_activities(self, since: float | None = None, max_pages: int = 60) -> list[dict]:
        """训练日志分页 JSON（每页 20 条），遇到早于 since 的即停。"""
        activities: list[dict] = []
        for page in range(1, max_pages + 1):
            data = self._get_json(
                ACTIVITIES_URL,
                params={"page": page, "new_activity_only": "false"},
                headers=XHR_HEADERS,
            )
            models = data.get("models") if isinstance(data, dict) else data
            if not models:
                break
            reached_since = False
            for model in models:
                activity = _normalize(model)
                if activity is None:
                    continue
                if since is not None and activity["start_ts"] is not None and activity["start_ts"] < since:
                    reached_since = True
                    break
                activities.append(activity)
            total = data.get("total") if isinstance(data, dict) else None
            if reached_since or len(models) < PAGE_SIZE or (total and page * PAGE_SIZE >= total):
                break
            time.sleep(self.sleep_sec)
        return activities

    def device_name(self, activity_id: str) -> str | None:
        """活动页设备名（Strava 设备映射给的，如 MyWhoosh / Zwift / Garmin Forerunner 255）。"""
        activity_id = self._require_activity_id(activity_id)
        response = self._get(ACTIVITY_URL % activity_id)
        self._check_auth(response)
        if response.status_code != 200:
            raise StravaWebError(f"读取活动页失败 HTTP {response.status_code}: {activity_id}")
        matched = DEVICE_RE.search(getattr(response, "text", "") or "")
        return matched.group(1).strip() if matched else None

    def download_original(self, activity_id: str) -> tuple[str, bytes]:
        """下载上传到 Strava 的原始文件（MyWhoosh 是 FIT），返回 (文件名, 内容)。"""
        activity_id = self._require_activity_id(activity_id)
        response = self._get(EXPORT_URL % activity_id, timeout=120)
        self._check_auth(response)
        if response.status_code != 200:
            raise StravaWebError(f"下载原始文件失败 HTTP {response.status_code}: {activity_id}")
        data = getattr(response, "content", b"") or b""
        if len(data) < MIN_FILE_BYTES or FIT_MAGIC not in data[:16]:
            raise StravaWebError(f"原始文件不是有效 FIT: {activity_id}")
        disposition = (getattr(response, "headers", None) or {}).get("content-disposition", "")
        matched = FILENAME_RE.search(disposition)
        return (matched.group(1) if matched else f"{activity_id}.fit"), data
