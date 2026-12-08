import json
from pathlib import Path

import pytest

from src.garmin_reader import (
    GarminReader,
    parse_avg_sleeping_hr,
    parse_readiness,
    parse_respiration,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name):
    return json.loads((FIXTURES / name).read_text())


class FakeClient:
    def __init__(self, respiration=None, readiness=None, sleep=None, error=None):
        self._respiration = respiration
        self._readiness = readiness
        self._sleep = sleep
        self._error = error

    def _maybe_raise(self):
        if self._error is not None:
            raise self._error

    def get_respiration_data(self, date):
        self._maybe_raise()
        return self._respiration

    def get_training_readiness(self, date):
        self._maybe_raise()
        return self._readiness

    def get_sleep_data(self, date):
        self._maybe_raise()
        return self._sleep


def test_parse_respiration_from_fixture():
    assert parse_respiration(_fixture("garmin_respiration.json")) == 12.5


def test_parse_readiness_from_fixture_returns_none():
    # 探测时该账号无 readiness 数据；[] 即真实形态（无个人数据）
    assert parse_readiness(_fixture("garmin_readiness.json")) is None


def test_parse_readiness_picks_latest_snapshot():
    raw = [
        {"timestamp": "2026-12-07T09:00:00", "score": 62},
        {"timestamp": "2026-12-07T08:00:00", "score": 55},
    ]
    assert parse_readiness(raw) == 62


def test_parse_readiness_compares_timestamps_as_datetimes():
    # 字符串比较会误取 "T10" 的 62；按时间解析（无偏移按 UTC）10:00+08=02:00Z 早于 09:00Z → 55
    raw = [
        {"timestamp": "2026-12-07T10:00:00+08:00", "score": 62},
        {"timestamp": "2026-12-07T09:00:00", "score": 55},
    ]
    assert parse_readiness(raw) == 55


def test_parse_readiness_accepts_single_dict():
    assert parse_readiness({"score": 70}) == 70


def test_parse_avg_sleeping_hr_from_fixture():
    assert parse_avg_sleeping_hr(_fixture("garmin_sleep.json")) == 51.5


def test_parse_avg_sleeping_hr_none_when_missing():
    assert parse_avg_sleeping_hr({"dailySleepDTO": {}}) is None


def test_parse_handles_none_and_empty():
    for fn in (parse_respiration, parse_readiness, parse_avg_sleeping_hr):
        assert fn(None) is None
        assert fn({}) is None
        assert fn([]) is None


def test_get_day_metrics_maps_all_fields():
    reader = GarminReader(FakeClient(
        respiration=_fixture("garmin_respiration.json"),
        readiness=[],
        sleep=_fixture("garmin_sleep.json"),
    ))
    assert reader.get_day_metrics("2026-12-07") == {
        "respiration": 12.5,
        "readiness": None,
        "avgSleepingHR": 51.5,
    }


def test_get_day_metrics_missing_data_returns_nones():
    reader = GarminReader(FakeClient(respiration={}, readiness=[], sleep={}))
    assert reader.get_day_metrics("2026-12-07") == {
        "respiration": None,
        "readiness": None,
        "avgSleepingHR": None,
    }


def test_get_day_metrics_propagates_client_error():
    reader = GarminReader(FakeClient(error=RuntimeError("garmin down")))
    with pytest.raises(RuntimeError, match="garmin down"):
        reader.get_day_metrics("2026-12-07")
