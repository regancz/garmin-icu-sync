"""Intervals.icu Wellness merge 写入。"""

import requests

TARGET_FIELDS = ("respiration", "readiness", "avgSleepingHR")


class IcuError(Exception):
    """ICU 写入失败。"""


def build_payload(metrics: dict) -> dict:
    """只保留非 None 的目标字段，绝不混入其他键、绝不发 null。"""
    return {key: metrics[key] for key in TARGET_FIELDS if metrics.get(key) is not None}


class IcuWriter:
    def __init__(
        self,
        user_id: str,
        api_key: str,
        session=None,
        base_url: str = "https://intervals.icu/api/v1",
    ):
        self.user_id = user_id
        self.api_key = api_key
        self.session = session if session is not None else requests
        self.base_url = base_url

    def put_day(self, date: str, payload: dict) -> dict:
        url = f"{self.base_url}/athlete/{self.user_id}/wellness/{date}"
        body = {"id": date, **payload}
        try:
            response = self.session.put(
                url, json=body, auth=("API_KEY", self.api_key), timeout=30
            )
        except Exception as e:
            raise IcuError(f"写入 {date} 失败: {e}") from e
        if response.status_code >= 400:
            raise IcuError(f"写入 {date} 失败 HTTP {response.status_code}: {response.json()}")
        return response.json()
