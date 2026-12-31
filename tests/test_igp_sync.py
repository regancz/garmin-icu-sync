import datetime
import io
import os
import zipfile

import pytest

from src import igp_sync
from src.igp_sync import (
    build_file_name,
    fetch_garmin_activities,
    igp_has_activity,
    run_igp_sync,
)
from src.igp_writer import IgpError

FIT_BYTES = b"\x0e\x00\x00\x00\x00\x00\x00\x00.FIT" + b"\x00" * 2048


def _activity(activity_id, day, distance=10000, name="Ride"):
    return {
        "activityId": activity_id,
        "activityName": name,
        "startTimeLocal": f"{day} 07:00:00",
        "startTimeGMT": f"{day}T23:00:00",
        "distance": distance,
    }


class FakeGarmin:
    def __init__(self, activities, raw=FIT_BYTES, download_error_ids=()):
        self.activities = activities
        self.raw = raw
        self.download_error_ids = set(download_error_ids)
        self.downloads = []

    def get_activities(self, start, limit):
        return self.activities[start:start + limit]

    def download_activity(self, activity_id, dl_fmt=None):
        if activity_id in self.download_error_ids:
            raise RuntimeError(f"download boom {activity_id}")
        self.downloads.append(activity_id)
        return self.raw


class FakeIgp:
    def __init__(self, rows=(), upload_error_ids=(), verify=True):
        self.rows = list(rows)
        self.upload_error_ids = {str(i) for i in upload_error_ids}
        self.verify = verify
        self.uploads = []

    def fetch_all_activities(self):
        return self.rows

    def upload_file(self, path, file_name):
        activity_id = os.path.basename(path).split(".")[0]
        if activity_id in self.upload_error_ids:
            raise IgpError(f"upload boom {activity_id}")
        self.uploads.append((activity_id, file_name))

    def verify_uploaded(self, marker, max_wait_sec=90):
        return [{"rideId": f"r{marker}"}] if self.verify else []


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(igp_sync.time, "sleep", lambda *_: None)


def test_igp_has_activity_matches_title_id():
    rows = [{"title": "Ride_20261229_123"}]
    assert igp_has_activity(rows, _activity(123, "2026-12-29")) is True


def test_igp_has_activity_matches_neighbor_day_and_distance():
    rows = [{"title": "x", "startTime": "2026.12.28", "rideDistance": 37320}]
    assert igp_has_activity(rows, _activity(999, "2026-12-29", distance=37300)) is True


def test_igp_has_activity_false_when_distance_differs():
    rows = [{"title": "x", "startTime": "2026.12.29", "rideDistance": 10000}]
    assert igp_has_activity(rows, _activity(999, "2026-12-29", distance=30000)) is False


def test_igp_has_activity_ignores_other_id_substring():
    rows = [{"title": "Ride_20261229_123456789012", "startTime": "2026.12.29", "rideDistance": 30000}]
    assert igp_has_activity(rows, _activity(12345678901, "2026-12-29", distance=10000)) is False


def test_fetch_garmin_activities_stops_on_non_list_response():
    class DictGarmin:
        def get_activities(self, start, limit):
            return {"error": "boom"}

    assert fetch_garmin_activities(DictGarmin()) == []


def test_build_file_name_sanitizes_and_is_deterministic():
    activity = _activity(25538815188, "2026-12-29", name="Zwift - Cafe Ride")
    assert build_file_name(activity) == "Zwift_-_Cafe_Ride_20261229_25538815188"
    assert build_file_name(activity) == build_file_name(dict(activity))


def test_build_file_name_keeps_id_within_igp_title_limit():
    activity = _activity(25415039900, "2026-12-16", name="Zwift - Tempus Fugit in Watopia")
    name = build_file_name(activity)
    assert len(name) <= 50
    assert name.endswith("_20261216_25415039900")


def test_fetch_garmin_activities_stops_at_after():
    client = FakeGarmin(
        [
            _activity(3, "2026-12-29"),
            _activity(2, "2026-12-28"),
            _activity(1, "2026-12-01"),
        ]
    )
    got = fetch_garmin_activities(client, after=datetime.date(2026, 12, 28))
    assert [a["activityId"] for a in got] == [3, 2]


def test_fetch_garmin_activities_pages_until_exhausted():
    client = FakeGarmin([_activity(i, "2026-12-29") for i in range(150)])
    assert len(fetch_garmin_activities(client)) == 150


def test_run_igp_sync_uploads_only_missing(tmp_path):
    client = FakeGarmin(
        [
            _activity(1, "2026-12-27", distance=5000),
            _activity(2, "2026-12-28", distance=37320),
            _activity(3, "2026-12-29", distance=8000),
        ]
    )
    igp = FakeIgp(
        rows=[
            {"title": "Ride_20261227_1", "startTime": "2026.12.27", "rideDistance": 5000},
            {"title": "other", "startTime": "2026.12.28", "rideDistance": 37300},
        ]
    )
    report = run_igp_sync(client, igp, workdir=str(tmp_path))
    assert report["uploaded"] == ["3"]
    assert report["processed"] == ["3"]
    assert report["gap_days"] == ["2026-12-29"]
    assert report["remaining"] == 0
    assert client.downloads == ["3"]
    assert igp.uploads == [("3", "Ride_20261229_3.fit")]


def test_run_igp_sync_dry_run_touches_nothing(tmp_path):
    client = FakeGarmin([_activity(1, "2026-12-29")])
    igp = FakeIgp()
    report = run_igp_sync(client, igp, dry_run=True, workdir=str(tmp_path))
    assert report["uploaded"] == []
    assert report["processed"] == ["1"]
    assert client.downloads == []
    assert igp.uploads == []


def test_run_igp_sync_records_error_and_continues(tmp_path):
    client = FakeGarmin([_activity(1, "2026-12-28"), _activity(2, "2026-12-29")])
    igp = FakeIgp(upload_error_ids={1})
    report = run_igp_sync(client, igp, workdir=str(tmp_path))
    assert [e["activity"] for e in report["errors"]] == ["1"]
    assert report["uploaded"] == ["2"]


def test_run_igp_sync_unconfirmed_upload_is_error(tmp_path):
    client = FakeGarmin([_activity(1, "2026-12-29")])
    report = run_igp_sync(client, FakeIgp(verify=False), workdir=str(tmp_path))
    assert report["uploaded"] == []
    assert report["errors"][0]["activity"] == "1"


def test_run_igp_sync_skips_activity_without_original_file(tmp_path):
    client = FakeGarmin([_activity(1, "2026-12-29")], raw=b"tiny")
    report = run_igp_sync(client, FakeIgp(), workdir=str(tmp_path))
    assert report["skipped"] == ["1"]
    assert report["uploaded"] == []


def test_run_igp_sync_limit_reports_remaining(tmp_path):
    client = FakeGarmin([_activity(i, f"2026-12-2{i}") for i in (1, 2, 3)])
    report = run_igp_sync(client, FakeIgp(), limit=2, workdir=str(tmp_path))
    assert report["uploaded"] == ["1", "2"]
    assert report["remaining"] == 1


def test_run_igp_sync_extracts_fit_from_zip(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("123_ACTIVITY.fit", FIT_BYTES)
    client = FakeGarmin([_activity(123, "2026-12-29")], raw=buffer.getvalue())
    igp = FakeIgp()
    report = run_igp_sync(client, igp, workdir=str(tmp_path))
    assert report["uploaded"] == ["123"]
    assert igp.uploads == [("123", "Ride_20261229_123.fit")]
