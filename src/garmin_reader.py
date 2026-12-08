"""Garmin 每日指标读取与解析。"""


def parse_respiration(raw: dict | None) -> float | None:
    if not isinstance(raw, dict):
        return None
    return raw.get("avgSleepRespirationValue")


def parse_readiness(raw: list | dict | None) -> int | None:
    if isinstance(raw, dict):
        snapshots = [raw]
    elif isinstance(raw, list):
        snapshots = [s for s in raw if isinstance(s, dict)]
    else:
        return None
    if not snapshots:
        return None
    latest = max(snapshots, key=lambda s: s.get("timestamp") or s.get("timestampLocal") or "")
    score = latest.get("score")
    return None if score is None else int(score)


def parse_avg_sleeping_hr(raw: dict | None) -> float | None:
    if not isinstance(raw, dict):
        return None
    dto = raw.get("dailySleepDTO")
    if not isinstance(dto, dict):
        return None
    return dto.get("avgHeartRate")


class GarminReader:
    """从 garminconnect 同型 client 取每日指标并解析成目标字段。"""

    def __init__(self, client):
        self.client = client

    def get_day_metrics(self, date: str) -> dict:
        return {
            "respiration": parse_respiration(self.client.get_respiration_data(date)),
            "readiness": parse_readiness(self.client.get_training_readiness(date)),
            "avgSleepingHR": parse_avg_sleeping_hr(self.client.get_sleep_data(date)),
        }
