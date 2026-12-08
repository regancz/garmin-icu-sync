import datetime

from src.sync import run_sync

TODAY = datetime.date(2026, 12, 8)

EMPTY = {"respiration": None, "readiness": None, "avgSleepingHR": None}
DATA = {"respiration": 15.0, "readiness": None, "avgSleepingHR": 59.0}


class FakeReader:
    def __init__(self, metrics_by_date=None, error_dates=()):
        self.metrics_by_date = metrics_by_date or {}
        self.error_dates = set(error_dates)

    def get_day_metrics(self, date):
        if date in self.error_dates:
            raise RuntimeError(f"reader boom {date}")
        return self.metrics_by_date.get(date, dict(EMPTY))


class FakeWriter:
    def __init__(self, error_dates=()):
        self.calls = []
        self.error_dates = set(error_dates)

    def put_day(self, date, payload):
        self.calls.append((date, payload))
        if date in self.error_dates:
            raise Exception(f"writer boom {date}")
        return {"id": date}


def test_window_includes_today_and_lookback():
    report = run_sync(FakeReader(), FakeWriter(), days=3, today=TODAY)
    assert report["processed"] == ["2026-12-06", "2026-12-07", "2026-12-08"]


def test_writes_days_with_data_and_skips_empty():
    reader = FakeReader({"2026-12-06": dict(DATA), "2026-12-08": dict(DATA)})
    writer = FakeWriter()
    report = run_sync(reader, writer, days=3, today=TODAY)
    assert report["written"] == ["2026-12-06", "2026-12-08"]
    assert report["skipped"] == ["2026-12-07"]
    assert set(report["payloads"]) == {"2026-12-06", "2026-12-08"}


def test_payloads_contain_only_target_fields():
    dirty = {"respiration": 15.0, "readiness": None, "avgSleepingHR": None, "stress": 1, "sleepSecs": 99}
    report = run_sync(FakeReader({"2026-12-08": dirty}), FakeWriter(), days=1, today=TODAY)
    assert report["payloads"]["2026-12-08"] == {"respiration": 15.0}


def test_dry_run_does_not_call_writer():
    reader = FakeReader({"2026-12-08": dict(DATA)})
    writer = FakeWriter()
    report = run_sync(reader, writer, days=1, today=TODAY, dry_run=True)
    assert writer.calls == []
    assert report["written"] == []
    assert report["payloads"]["2026-12-08"] == {"respiration": 15.0, "avgSleepingHR": 59.0}


def test_reader_error_recorded_and_sync_continues():
    reader = FakeReader({"2026-12-06": dict(DATA), "2026-12-08": dict(DATA)},
                        error_dates={"2026-12-07"})
    report = run_sync(reader, FakeWriter(), days=3, today=TODAY)
    assert [e["date"] for e in report["errors"]] == ["2026-12-07"]
    assert report["written"] == ["2026-12-06", "2026-12-08"]
    assert report["processed"] == ["2026-12-06", "2026-12-07", "2026-12-08"]


def test_writer_error_recorded_and_sync_continues():
    reader = FakeReader({"2026-12-06": dict(DATA), "2026-12-07": dict(DATA), "2026-12-08": dict(DATA)})
    writer = FakeWriter(error_dates={"2026-12-07"})
    report = run_sync(reader, writer, days=3, today=TODAY)
    assert [e["date"] for e in report["errors"]] == ["2026-12-07"]
    assert report["written"] == ["2026-12-06", "2026-12-08"]
    assert [c[0] for c in writer.calls] == ["2026-12-06", "2026-12-07", "2026-12-08"]
