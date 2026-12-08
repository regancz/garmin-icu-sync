"""Garmin 每日指标读取与解析。"""

import datetime


def parse_respiration(raw: dict | None) -> float | None:
    if not isinstance(raw, dict):
        return None
    return raw.get("avgSleepRespirationValue")


def _parse_ts(value) -> datetime.datetime | None:
    """ISO 时间解析；带偏移转 UTC 去时区，无偏移按 UTC（Garmin timestamp 为 GMT）。"""
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return dt


def _snapshot_ts(snapshot: dict) -> str:
    return snapshot.get("timestamp") or snapshot.get("timestampLocal") or ""


def _more_recent(a: dict, b: dict) -> bool:
    va, vb = _snapshot_ts(a), _snapshot_ts(b)
    da, db = _parse_ts(va), _parse_ts(vb)
    if da is not None and db is not None:
        return da > db
    return va > vb


def parse_readiness(raw: list | dict | None) -> int | None:
    if isinstance(raw, dict):
        snapshots = [raw]
    elif isinstance(raw, list):
        snapshots = [s for s in raw if isinstance(s, dict)]
    else:
        return None
    if not snapshots:
        return None
    latest = snapshots[0]
    for snapshot in snapshots[1:]:
        if _more_recent(snapshot, latest):
            latest = snapshot
    score = latest.get("score")
    return None if score is None else int(score)


def parse_avg_sleeping_hr(raw: dict | None) -> float | None:
    if not isinstance(raw, dict):
        return None
    dto = raw.get("dailySleepDTO")
    if not isinstance(dto, dict):
        return None
    return dto.get("avgHeartRate")


def _latest_weight_entry(raw: dict | None) -> dict | None:
    if not isinstance(raw, dict):
        return None
    entries = [e for e in (raw.get("dateWeightList") or []) if isinstance(e, dict)]
    if not entries:
        return None
    return max(entries, key=lambda e: e.get("date") or 0)


def parse_weight(raw: dict | None) -> float | None:
    entry = _latest_weight_entry(raw)
    grams = entry.get("weight") if entry else None
    return None if grams is None else round(grams / 1000, 3)


def parse_body_fat(raw: dict | None) -> float | None:
    entry = _latest_weight_entry(raw)
    return entry.get("bodyFat") if entry else None


class GarminReader:
    """从 garminconnect 同型 client 取每日指标并解析成目标字段。"""

    def __init__(self, client):
        self.client = client

    def get_day_metrics(self, date: str) -> dict:
        body = self.client.get_body_composition(date, date)
        return {
            "respiration": parse_respiration(self.client.get_respiration_data(date)),
            "readiness": parse_readiness(self.client.get_training_readiness(date)),
            "avgSleepingHR": parse_avg_sleeping_hr(self.client.get_sleep_data(date)),
            "weight": parse_weight(body),
            "bodyFat": parse_body_fat(body),
        }
