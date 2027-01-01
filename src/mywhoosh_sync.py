"""Strava（MyWhoosh）→ Garmin：按设备名挑出 MyWhoosh 活动，下载原始 FIT 导入 Garmin。

Garmin 侧用 import_activity（import 语义，不会被 Garmin 回推到 Strava 造成循环重复），
导入后按 Strava 活动名改标题（Garmin 导入的标题是 sport 派生的默认名）。
已同步的 Strava activity id 记在 state 文件；Garmin 已有同起点活动时也跳过。
"""

import datetime
import json
import os
import time

from src.igp_sync import fetch_garmin_activities
from src.strava_web import valid_activity_id

DEFAULT_KEYWORDS = ("mywhoosh",)
STATE_FILE = "data/mywhoosh_state.json"
WORKDIR = "data/mywhoosh_uploads"
REQUEST_INTERVAL_SEC = 0.4
UPLOAD_INTERVAL_SEC = 3
START_TOLERANCE_SEC = 300
DURATION_TOLERANCE_SEC = 300
UPLOAD_CONSENT_HINT = "Garmin 未授予上传同意（DI_CONNECT_UPLOAD），在 Garmin Connect 网页同意后再跑"


class MyWhooshError(Exception):
    """MyWhoosh → Garmin 同步失败。"""


def matches_keywords(text, keywords) -> bool:
    if not text:
        return False
    lowered = str(text).lower()
    return any(str(keyword).lower() in lowered for keyword in keywords)


def is_mywhoosh(device, name, keywords=DEFAULT_KEYWORDS) -> bool:
    """设备名优先：MyWhoosh 活动常被改名（如 "Stage 1: Specialized Mission"），标题兜底。"""
    return matches_keywords(device, keywords) or matches_keywords(name, keywords)


def load_state(path: str = STATE_FILE) -> set[str]:
    if not os.path.exists(path):
        return set()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return set()
    synced = data.get("synced") if isinstance(data, dict) else None
    return {str(item) for item in synced} if isinstance(synced, list) else set()


def save_state(path: str, synced: set[str]) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"synced": sorted(synced)}, f, ensure_ascii=False, indent=2)


def _strava_local_start(activity: dict) -> datetime.datetime | None:
    """Strava 的 start_date_local_raw 是本地墙上时间（按 UTC 解读即本地时间）。"""
    value = activity.get("start_ts")
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return datetime.datetime.fromtimestamp(float(value), datetime.timezone.utc).replace(tzinfo=None)


def _garmin_local_start(row: dict) -> datetime.datetime | None:
    value = row.get("startTimeLocal")
    if not value:
        return None
    try:
        return datetime.datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def garmin_has_activity(garmin_activities: list[dict], activity: dict) -> bool:
    """Garmin 是否已有这条活动：本地起点差 ≤5 分钟，且移动时长差 ≤5 分钟（缺时长字段时只看起点）。"""
    start = _strava_local_start(activity)
    if start is None:
        return False
    duration = activity.get("moving") or activity.get("elapsed")
    for row in garmin_activities:
        if not isinstance(row, dict):
            continue
        row_start = _garmin_local_start(row)
        if row_start is None or abs((row_start - start).total_seconds()) > START_TOLERANCE_SEC:
            continue
        row_duration = row.get("duration") or row.get("elapsedDuration")
        if duration is None or not isinstance(row_duration, (int, float)):
            return True
        if abs(float(row_duration) - float(duration)) <= DURATION_TOLERANCE_SEC:
            return True
    return False


def is_duplicate(text) -> bool:
    lowered = str(text).lower()
    return "duplicate" in lowered or "already exists" in lowered


def imported_activity_id(result) -> str | None:
    if not isinstance(result, dict):
        return None
    for key in ("successes", "files"):
        entries = result.get(key)
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict) and entry.get("activityId"):
                    return str(entry["activityId"])
    activity_id = result.get("activityId")
    return str(activity_id) if activity_id else None


def failure_message(result) -> str:
    if not isinstance(result, dict):
        return ""
    messages = []
    for key in ("failures", "files"):
        entries = result.get(key)
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict):
                    message = entry.get("message") or entry.get("status")
                    if message:
                        messages.append(str(message))
    return "; ".join(messages)


def _consent_granted(client) -> bool:
    check = getattr(client, "has_upload_consent", None)
    if not callable(check):
        return True
    try:
        return bool(check())
    except Exception:
        return True


def _import_one(strava, client, activity: dict, garmin_activities: list[dict], workdir: str):
    """返回 (状态, Garmin 活动 id)；状态为 uploaded / garmin / duplicate。"""
    activity_id = activity["id"]
    if garmin_has_activity(garmin_activities, activity):
        return "garmin", None
    _, data = strava.download_original(activity_id)
    path = os.path.join(workdir, f"{activity_id}.fit")
    try:
        with open(path, "wb") as f:
            f.write(data)
        try:
            result = client.import_activity(path)
        except Exception as e:
            if is_duplicate(e):
                return "duplicate", None
            raise
        garmin_id = imported_activity_id(result)
        if garmin_id is None:
            message = failure_message(result)
            if is_duplicate(message):
                return "duplicate", None
            raise MyWhooshError(message or "Garmin 导入未返回活动 id")
        return "uploaded", garmin_id
    finally:
        # 临时 FIT 不留盘：导入失败时下次重跑会重新下载
        try:
            os.remove(path)
        except OSError:
            pass


def run_mywhoosh_sync(
    strava,
    client,
    days: int = 7,
    limit: int = 20,
    dry_run: bool = False,
    keywords=None,
    state_path: str = STATE_FILE,
    workdir: str = WORKDIR,
) -> dict:
    """把回看窗口内的 MyWhoosh 活动导入 Garmin，单条失败不中断。"""
    keywords = tuple(keywords or DEFAULT_KEYWORDS)
    since = time.time() - days * 86400
    activities = strava.list_activities(since=since)
    activities.sort(key=lambda a: a["start_ts"] or 0)
    synced = load_state(state_path)

    report = {
        "processed": [],
        "uploaded": [],
        "skipped": [],
        "errors": [],
        "renamed": [],
        "candidates": [],
        "remaining": 0,
    }

    pending = []
    for activity in activities:
        activity_id = valid_activity_id(activity.get("id"))
        if activity_id is None:
            report["errors"].append({"activity": str(activity.get("id")), "error": "非法 activity id"})
            continue
        activity["id"] = activity_id
        if activity_id in synced:
            report["skipped"].append({"activity": activity_id, "reason": "state"})
            continue
        try:
            device = strava.device_name(activity_id)
        except Exception as e:
            report["errors"].append({"activity": activity_id, "error": str(e)})
            continue
        if not is_mywhoosh(device, activity["name"], keywords):
            continue
        report["candidates"].append(activity_id)
        pending.append(activity)
        time.sleep(REQUEST_INTERVAL_SEC)

    selected = pending[:limit]
    report["processed"] = [a["id"] for a in selected]
    report["remaining"] = max(0, len(pending) - limit)
    if dry_run:
        return report
    if selected and not _consent_granted(client):
        report["errors"].append({"activity": "-", "error": UPLOAD_CONSENT_HINT})
        return report

    after = (
        datetime.datetime.fromtimestamp(since, datetime.timezone.utc) - datetime.timedelta(days=1)
    ).date()
    garmin_activities = fetch_garmin_activities(client, after=after) if selected else []
    os.makedirs(workdir, exist_ok=True)

    for activity in selected:
        activity_id = activity["id"]
        try:
            status, garmin_id = _import_one(strava, client, activity, garmin_activities, workdir)
        except Exception as e:
            report["errors"].append({"activity": activity_id, "error": str(e)})
            continue
        if status == "uploaded":
            report["uploaded"].append(activity_id)
            if activity["name"]:
                try:
                    client.set_activity_name(garmin_id, activity["name"])
                    report["renamed"].append(activity_id)
                except Exception as e:
                    report["errors"].append({"activity": activity_id, "error": f"改名失败: {e}"})
        else:
            report["skipped"].append({"activity": activity_id, "reason": status})
        synced.add(activity_id)
        save_state(state_path, synced)
        time.sleep(UPLOAD_INTERVAL_SEC)

    return report
