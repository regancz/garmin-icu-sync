"""Garmin → iGPSPORT 补缺同步：读 iGPSPORT 已有记录，补传 Garmin 有而它没有的活动。"""

import datetime
import io
import os
import re
import time
import zipfile

from garminconnect import Garmin

from src.igp_writer import IgpError, sniff_extension

PAGE_SIZE = 100
DISTANCE_TOLERANCE_RATIO = 0.02
DISTANCE_TOLERANCE_MIN_M = 500
UPLOAD_INTERVAL_SEC = 3
IGP_TITLE_MAX = 50


def _local_day(activity: dict) -> str:
    return (activity.get("startTimeLocal") or "")[:10]


def build_file_name(activity: dict) -> str:
    """确定性文件名：iGPSPORT 用它当活动标题，也是服务端去重依据。

    iGPSPORT 会把标题截断到 50 字符，标题部分必须给日期和 Garmin ID 留够位置，
    否则 ID 被截掉会导致按 ID 校验和判重失效。
    """
    title = re.sub(r'[<>:"/\\|?*\s]+', "_", activity.get("activityName") or "Garmin").strip("_")
    title = title or "Garmin"
    day = _local_day(activity).replace("-", "") or "00000000"
    suffix = f"_{day}_{activity['activityId']}"
    return f"{title[:max(1, IGP_TITLE_MAX - len(suffix))]}{suffix}"


def igp_has_activity(igp_rows: list[dict], activity: dict) -> bool:
    """iGPSPORT 是否已有对应活动：标题以 _Garmin activityId 结尾，或日期 ±1 天且距离差 ≤2%（至少 500m）。

    iGPSPORT 的 startTime 与 Garmin 本地日期可能差一天（时区来源不同），所以按 ±1 天匹配。
    """
    activity_id = str(activity["activityId"])
    for row in igp_rows:
        matched = re.search(r"_(\d+)$", row.get("title") or "")
        if matched and matched.group(1) == activity_id:
            return True

    try:
        day = datetime.date.fromisoformat(_local_day(activity))
    except ValueError:
        return False
    target_days = {(day + datetime.timedelta(days=delta)).isoformat() for delta in (-1, 0, 1)}

    distance = int(round(activity.get("distance") or 0))
    tolerance = max(DISTANCE_TOLERANCE_MIN_M, int(distance * DISTANCE_TOLERANCE_RATIO))
    for row in igp_rows:
        if (row.get("startTime") or "").replace(".", "-")[:10] not in target_days:
            continue
        try:
            row_distance = int(round(float(row.get("rideDistance") or 0)))
        except (TypeError, ValueError):
            continue
        if abs(row_distance - distance) <= tolerance:
            return True
    return False


def fetch_garmin_activities(client, after: datetime.date | None = None) -> list[dict]:
    """按时间倒序分页拉 Garmin 活动，遇到早于 after 的即停。"""
    activities: list[dict] = []
    start = 0
    while True:
        page = client.get_activities(start, PAGE_SIZE)
        if not isinstance(page, list) or not page:
            break
        reached_after = False
        for activity in page:
            day = _local_day(activity)
            if after and day and day < after.isoformat():
                reached_after = True
                break
            activities.append(activity)
        if reached_after or len(page) < PAGE_SIZE:
            break
        start += PAGE_SIZE
    return activities


def download_original(client, activity_id: str, dest: str) -> bool:
    """下载 Garmin 原始文件（zip 则解出第一个条目）写入 dest；无有效文件返回 False。"""
    raw = client.download_activity(activity_id, dl_fmt=Garmin.ActivityDownloadFormat.ORIGINAL)
    if not raw:
        return False
    data = raw
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = [name for name in archive.namelist() if not name.endswith("/")]
            if not entries:
                return False
            data = archive.read(entries[0])
    if len(data) < 1024:
        return False
    with open(dest, "wb") as f:
        f.write(data)
    return True


def run_igp_sync(
    client,
    writer,
    after: datetime.date | None = None,
    limit: int = 20,
    dry_run: bool = False,
    workdir: str = "data/igp_uploads",
) -> dict:
    """补传 iGPSPORT 缺的 Garmin 活动，单条失败不中断。"""
    igp_rows = writer.fetch_all_activities()
    activities = fetch_garmin_activities(client, after)
    missing = [a for a in activities if not igp_has_activity(igp_rows, a)]
    missing.sort(key=lambda a: a.get("startTimeGMT") or "")

    report = {
        "processed": [str(a["activityId"]) for a in missing[:limit]],
        "uploaded": [],
        "skipped": [],
        "errors": [],
        "gap_days": sorted({_local_day(a) for a in missing if _local_day(a)}),
        "remaining": max(0, len(missing) - limit),
        "igp_total": len(igp_rows),
        "garmin_total": len(activities),
    }
    if dry_run:
        return report

    os.makedirs(workdir, exist_ok=True)
    for activity in missing[:limit]:
        activity_id = str(activity["activityId"])
        path = os.path.join(workdir, f"{activity_id}.fit")
        try:
            if not download_original(client, activity_id, path):
                report["skipped"].append(activity_id)
                continue
            with open(path, "rb") as f:
                ext = sniff_extension(f.read(512))
            writer.upload_file(path, f"{build_file_name(activity)}{ext}")
            if not writer.verify_uploaded(activity_id):
                raise IgpError("已提交但未确认入库")
            report["uploaded"].append(activity_id)
        except Exception as e:
            report["errors"].append({"activity": activity_id, "error": str(e)})
            continue
        time.sleep(UPLOAD_INTERVAL_SEC)

    return report
