"""MyWhoosh → Garmin：设备名识别、判重、导入、改名、state 持久化。"""

import json
import os

import pytest

from src import mywhoosh_sync
from src.mywhoosh_sync import (
    garmin_has_activity,
    imported_activity_id,
    is_mywhoosh,
    load_state,
    run_mywhoosh_sync,
)

FIT_BYTES = b"\x0e\x00\x00\x00\x00\x00\x00\x00.FIT" + b"\x00" * 2048
START = 1798749606  # start_date_local_raw：本地墙上时间 2026-12-31 20:40:06（UTC+8）


def _activity(activity_id, name="MyWhoosh Ride", start=START, moving=2298):
    return {
        "id": str(activity_id),
        "name": name,
        "sport_type": "VirtualRide",
        "start_ts": float(start),
        "elapsed": float(moving),
        "moving": float(moving),
        "distance": 23396.5,
    }


def _garmin_row(activity_id, local="2026-12-31 20:40:06", duration=2298):
    return {"activityId": activity_id, "startTimeLocal": local, "duration": duration}


class FakeStrava:
    def __init__(self, activities, devices, original=FIT_BYTES, device_error_ids=(), download_error_ids=()):
        self.activities = list(activities)
        self.devices = {str(k): v for k, v in dict(devices).items()}
        self.original = original
        self.device_error_ids = {str(i) for i in device_error_ids}
        self.download_error_ids = {str(i) for i in download_error_ids}
        self.since = None
        self.device_calls = []
        self.downloads = []

    def list_activities(self, since=None):
        self.since = since
        return [dict(a) for a in self.activities]

    def device_name(self, activity_id):
        self.device_calls.append(activity_id)
        if activity_id in self.device_error_ids:
            raise RuntimeError(f"device boom {activity_id}")
        return self.devices.get(activity_id)

    def download_original(self, activity_id):
        if activity_id in self.download_error_ids:
            raise RuntimeError(f"download boom {activity_id}")
        self.downloads.append(activity_id)
        return f"{activity_id}.fit", self.original


class FakeGarmin:
    def __init__(
        self,
        activities=(),
        import_result=None,
        import_error_ids=(),
        rename_error_ids=(),
        consent=True,
    ):
        self.activities = list(activities)
        self.import_result = import_result
        self.import_error_ids = {str(i) for i in import_error_ids}
        self.rename_error_ids = {str(i) for i in rename_error_ids}
        self.consent = consent
        self.imports = []
        self.renames = []

    def get_activities(self, start, limit):
        return self.activities[start : start + limit]

    def has_upload_consent(self):
        return self.consent

    def import_activity(self, path):
        activity_id = os.path.basename(path).split(".")[0]
        if activity_id in self.import_error_ids:
            raise RuntimeError(f"import boom {activity_id}")
        self.imports.append(activity_id)
        if self.import_result is not None:
            return self.import_result
        return {"successes": [{"activityId": f"g{activity_id}"}]}

    def set_activity_name(self, activity_id, title):
        if str(activity_id) in self.rename_error_ids:
            raise RuntimeError("rename boom")
        self.renames.append((str(activity_id), title))


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(mywhoosh_sync.time, "sleep", lambda *_: None)


def test_is_mywhoosh_prefers_device_then_falls_back_to_name():
    assert is_mywhoosh("MyWhoosh", "Stage 1: Specialized Mission") is True
    assert is_mywhoosh(None, "MyWhoosh - Al Wathba-L") is True
    assert is_mywhoosh("Zwift", "Zwift - Aerobic") is False
    assert is_mywhoosh(None, None) is False


def test_is_mywhoosh_honors_custom_keywords():
    assert is_mywhoosh("Rouvy", "Ride", keywords=("rouvy",)) is True
    assert is_mywhoosh("MyWhoosh", "Ride", keywords=("rouvy",)) is False


def test_garmin_has_activity_matches_local_start_and_duration():
    activity = _activity(1)
    assert garmin_has_activity([_garmin_row(9)], activity) is True
    assert garmin_has_activity([_garmin_row(9, local="2026-12-31 21:00:00")], activity) is False
    assert garmin_has_activity([_garmin_row(9, duration=6000)], activity) is False
    assert garmin_has_activity([], activity) is False


def test_garmin_has_activity_falls_back_to_start_when_duration_missing():
    activity = _activity(1)
    row = {"activityId": 9, "startTimeLocal": "2026-12-31 20:40:06"}
    assert garmin_has_activity([row], activity) is True


def test_imported_activity_id_reads_successes_files_and_root():
    assert imported_activity_id({"successes": [{"activityId": 7}]}) == "7"
    assert imported_activity_id({"files": [{"activityId": 8}]}) == "8"
    assert imported_activity_id({"activityId": 9}) == "9"
    assert imported_activity_id({"failures": [{"message": "boom"}]}) is None
    assert imported_activity_id(None) is None


def test_run_imports_only_mywhoosh_devices(tmp_path):
    strava = FakeStrava(
        [_activity(1, name="MyWhoosh Ride"), _activity(2, name="Zwift - Aerobic"), _activity(3, name="Stage 1")],
        {1: "MyWhoosh", 2: "Zwift", 3: "MyWhoosh"},
    )
    garmin = FakeGarmin()
    report = run_mywhoosh_sync(strava, garmin, state_path=str(tmp_path / "s.json"), workdir=str(tmp_path / "w"))
    assert report["uploaded"] == ["1", "3"]
    assert report["candidates"] == ["1", "3"]
    assert report["errors"] == []
    assert strava.downloads == ["1", "3"]
    assert garmin.imports == ["1", "3"]
    assert garmin.renames == [("g1", "MyWhoosh Ride"), ("g3", "Stage 1")]
    assert load_state(str(tmp_path / "s.json")) == {"1", "3"}


def test_run_skips_ids_already_in_state(tmp_path):
    state = tmp_path / "s.json"
    state.write_text(json.dumps({"synced": ["1"]}))
    strava = FakeStrava([_activity(1), _activity(2)], {1: "MyWhoosh", 2: "MyWhoosh"})
    garmin = FakeGarmin()
    report = run_mywhoosh_sync(strava, garmin, state_path=str(state), workdir=str(tmp_path / "w"))
    assert report["uploaded"] == ["2"]
    assert report["skipped"] == [{"activity": "1", "reason": "state"}]
    assert strava.device_calls == ["2"]


def test_run_skips_when_garmin_already_has_activity(tmp_path):
    strava = FakeStrava([_activity(1)], {1: "MyWhoosh"})
    garmin = FakeGarmin(activities=[_garmin_row(99)])
    report = run_mywhoosh_sync(strava, garmin, state_path=str(tmp_path / "s.json"), workdir=str(tmp_path / "w"))
    assert report["uploaded"] == []
    assert report["skipped"] == [{"activity": "1", "reason": "garmin"}]
    assert garmin.imports == []
    assert strava.downloads == []
    assert load_state(str(tmp_path / "s.json")) == {"1"}


def test_run_dry_run_touches_nothing(tmp_path):
    state = tmp_path / "s.json"
    strava = FakeStrava([_activity(1)], {1: "MyWhoosh"})
    garmin = FakeGarmin()
    report = run_mywhoosh_sync(
        strava, garmin, dry_run=True, state_path=str(state), workdir=str(tmp_path / "w")
    )
    assert report["processed"] == ["1"]
    assert report["uploaded"] == []
    assert garmin.imports == []
    assert strava.downloads == []
    assert not state.exists()


def test_run_treats_duplicate_import_as_skipped(tmp_path):
    class DuplicateGarmin(FakeGarmin):
        def import_activity(self, path):
            self.imports.append(os.path.basename(path))
            raise RuntimeError("Activity already exists (duplicate): 1.fit")

    strava = FakeStrava([_activity(1)], {1: "MyWhoosh"})
    report = run_mywhoosh_sync(
        strava, DuplicateGarmin(), state_path=str(tmp_path / "s.json"), workdir=str(tmp_path / "w")
    )
    assert report["uploaded"] == []
    assert report["skipped"] == [{"activity": "1", "reason": "duplicate"}]
    assert report["errors"] == []
    assert load_state(str(tmp_path / "s.json")) == {"1"}


def test_run_treats_duplicate_failure_result_as_skipped(tmp_path):
    strava = FakeStrava([_activity(1)], {1: "MyWhoosh"})
    garmin = FakeGarmin(import_result={"failures": [{"message": "Duplicate activity"}]})
    report = run_mywhoosh_sync(strava, garmin, state_path=str(tmp_path / "s.json"), workdir=str(tmp_path / "w"))
    assert report["skipped"] == [{"activity": "1", "reason": "duplicate"}]
    assert report["errors"] == []


def test_run_records_error_and_continues(tmp_path):
    strava = FakeStrava(
        [_activity(1), _activity(2)], {1: "MyWhoosh", 2: "MyWhoosh"}, download_error_ids={1}
    )
    garmin = FakeGarmin()
    report = run_mywhoosh_sync(
        strava, garmin, state_path=str(tmp_path / "s.json"), workdir=str(tmp_path / "w")
    )
    assert [e["activity"] for e in report["errors"]] == ["1"]
    assert report["uploaded"] == ["2"]
    assert load_state(str(tmp_path / "s.json")) == {"2"}


def test_run_records_device_lookup_error(tmp_path):
    strava = FakeStrava([_activity(1), _activity(2)], {2: "MyWhoosh"}, device_error_ids={1})
    garmin = FakeGarmin()
    report = run_mywhoosh_sync(strava, garmin, state_path=str(tmp_path / "s.json"), workdir=str(tmp_path / "w"))
    assert [e["activity"] for e in report["errors"]] == ["1"]
    assert report["uploaded"] == ["2"]


def test_run_import_failure_is_error(tmp_path):
    strava = FakeStrava([_activity(1)], {1: "MyWhoosh"})
    garmin = FakeGarmin(import_error_ids={1})
    report = run_mywhoosh_sync(strava, garmin, state_path=str(tmp_path / "s.json"), workdir=str(tmp_path / "w"))
    assert report["uploaded"] == []
    assert report["errors"][0]["activity"] == "1"
    assert load_state(str(tmp_path / "s.json")) == set()


def test_run_rename_failure_keeps_upload_and_reports_error(tmp_path):
    strava = FakeStrava([_activity(1)], {1: "MyWhoosh"})
    garmin = FakeGarmin(rename_error_ids={"g1"})
    report = run_mywhoosh_sync(strava, garmin, state_path=str(tmp_path / "s.json"), workdir=str(tmp_path / "w"))
    assert report["uploaded"] == ["1"]
    assert report["renamed"] == []
    assert "改名失败" in report["errors"][0]["error"]
    assert load_state(str(tmp_path / "s.json")) == {"1"}


def test_run_limit_reports_remaining(tmp_path):
    strava = FakeStrava(
        [_activity(i, start=START + i) for i in (1, 2, 3)], {1: "MyWhoosh", 2: "MyWhoosh", 3: "MyWhoosh"}
    )
    garmin = FakeGarmin()
    report = run_mywhoosh_sync(
        strava, garmin, limit=2, state_path=str(tmp_path / "s.json"), workdir=str(tmp_path / "w")
    )
    assert report["uploaded"] == ["1", "2"]
    assert report["remaining"] == 1


def test_run_requires_upload_consent_before_importing(tmp_path):
    strava = FakeStrava([_activity(1)], {1: "MyWhoosh"})
    garmin = FakeGarmin(consent=False)
    report = run_mywhoosh_sync(strava, garmin, state_path=str(tmp_path / "s.json"), workdir=str(tmp_path / "w"))
    assert garmin.imports == []
    assert report["errors"][0]["activity"] == "-"
    assert "上传同意" in report["errors"][0]["error"]


def test_load_state_tolerates_missing_and_broken_file(tmp_path):
    assert load_state(str(tmp_path / "nope.json")) == set()
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    assert load_state(str(broken)) == set()


def test_run_rejects_non_numeric_activity_id(tmp_path):
    strava = FakeStrava([{**_activity(1), "id": "../../evil"}], {})
    garmin = FakeGarmin()
    report = run_mywhoosh_sync(strava, garmin, state_path=str(tmp_path / "s.json"), workdir=str(tmp_path / "w"))
    assert report["errors"][0]["error"] == "非法 activity id"
    assert strava.device_calls == []
    assert garmin.imports == []


def test_run_removes_temporary_fit_after_import(tmp_path):
    workdir = tmp_path / "w"
    strava = FakeStrava([_activity(1)], {1: "MyWhoosh"})
    run_mywhoosh_sync(strava, FakeGarmin(), state_path=str(tmp_path / "s.json"), workdir=str(workdir))
    assert list(workdir.iterdir()) == []


def test_run_removes_temporary_fit_after_failure(tmp_path):
    workdir = tmp_path / "w"
    strava = FakeStrava([_activity(1)], {1: "MyWhoosh"})
    garmin = FakeGarmin(import_error_ids={1})
    run_mywhoosh_sync(strava, garmin, state_path=str(tmp_path / "s.json"), workdir=str(workdir))
    assert list(workdir.iterdir()) == []
