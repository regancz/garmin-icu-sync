import datetime

from src.weight_sync import build_weigh_in, push_records

RECORD = {
    "Date": "2020-01-02 07:35:04",
    "Timestamp": 1577921704.0,
    "Weight": 71.0,
    "BMI": 22.5,
    "BodyFat": 15.5,
    "BodyWater": 62.0,
    "BoneMass": 3.1,
    "MuscleMass": 32.5,
    "BasalMetabolism": 1650,
    "MetabolicAge": 30,
    "VisceralFat": 3,
    "BodyScore": 80,
}


def test_build_weigh_in_maps_fields():
    out = build_weigh_in(RECORD)
    assert out["timestamp"] == datetime.datetime.fromtimestamp(1577921704.0).isoformat(timespec="seconds")
    assert out == {
        "timestamp": out["timestamp"],
        "weight": 71.0,
        "percent_fat": 15.5,
        "percent_hydration": 62.0,
        "bone_mass": 3.1,
        "muscle_mass": 32.5,
        "basal_met": 1650,
        "metabolic_age": 30,
        "visceral_fat_rating": 3,
        "bmi": 22.5,
    }


def test_build_weigh_in_zero_values_become_none():
    out = build_weigh_in({"Timestamp": 1.0, "Weight": 70.0, "BodyFat": 0.0, "BMI": 0.0})
    assert out["percent_fat"] is None
    assert out["bmi"] is None
    assert out["bone_mass"] is None


class FakeGarmin:
    def __init__(self, existing=None, error_on=None):
        self._existing = existing or []
        self._error_on = error_on or set()
        self.added = []

    def get_weigh_ins(self, start, end):
        # 与真实 Garmin 一致：date=本地毫秒，timestampGMT=UTC 毫秒
        metrics = [
            {"date": ts_ms + 28800000, "timestampGMT": ts_ms}
            for ts_ms in self._existing
        ]
        return {"dailyWeightSummaries": [{"allWeightMetrics": metrics, "latestWeight": None}]}

    def add_body_composition(self, **kwargs):
        self.added.append(kwargs)
        if kwargs["weight"] in self._error_on:
            raise RuntimeError("garmin push failed")
        return {}


def test_push_skips_existing_timestamps():
    # RECORD.Timestamp=1577921704（UTC 秒）；Garmin 侧 timestampGMT=1577921704000 应命中去重
    garmin = FakeGarmin(existing=[1577921704000])
    report = push_records(garmin, [dict(RECORD)])
    assert report["skipped"] == [RECORD["Date"]]
    assert report["pushed"] == []
    assert garmin.added == []


def test_push_calls_add_body_composition():
    garmin = FakeGarmin()
    report = push_records(garmin, [dict(RECORD)])
    assert report["pushed"] == [RECORD["Date"]]
    assert len(garmin.added) == 1
    assert garmin.added[0] == build_weigh_in(RECORD)


def test_push_dry_run_makes_no_calls():
    garmin = FakeGarmin()
    report = push_records(garmin, [dict(RECORD)], dry_run=True)
    assert report["pushed"] == [RECORD["Date"]]
    assert garmin.added == []


def test_push_error_isolated_per_record():
    r1 = dict(RECORD)
    r2 = dict(RECORD, Timestamp=1578008104.0, Date="2020-01-03 07:35:04", Weight=72.0)
    garmin = FakeGarmin(error_on={71.0})
    report = push_records(garmin, [r1, r2])
    assert [e["record"] for e in report["errors"]] == [RECORD["Date"]]
    assert report["pushed"] == ["2020-01-03 07:35:04"]


def test_run_weight_step_wires_fetch_push_and_token_save(tmp_path, monkeypatch):
    import json

    from src import weight_sync

    class StubXiaomi:
        def __init__(self, username=None, password=None, region="cn"):
            self.creds = None

        def set_credentials(self, user_id, ssecurity_encoded, pass_token):
            self.creds = (user_id, pass_token)

        def login_from_token(self):
            return {"userId": 9, "passToken": "nt", "ssecurity": "ns"}

        def get_model_weights(self, model):
            return [dict(RECORD)]

        def get_fitness_data_by_time(self, key="weight"):
            return []

    monkeypatch.setattr(weight_sync, "XiaomiClient", StubXiaomi)
    config = {"xiaomi": {"username": "u1", "password": "pw",
                         "token": {"userId": 1, "passToken": "t", "ssecurity": "s"}}}
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))

    garmin = FakeGarmin()
    report = weight_sync.run_weight_step(config, garmin, config_path=str(path))

    assert report == {"fetched": 1, "pushed": [RECORD["Date"]], "skipped": [], "errors": []}
    saved = json.loads(path.read_text())
    assert saved["xiaomi"]["token"]["passToken"] == "nt"


def test_run_weight_step_xiaomi_error_isolated(tmp_path, monkeypatch):
    from src import weight_sync

    class BrokenXiaomi:
        def __init__(self, username=None, password=None, region="cn"):
            pass

        def set_credentials(self, **kwargs):
            pass

        def login_from_token(self):
            return None

        def get_model_weights(self, model):
            raise RuntimeError("502 Bad Gateway")

        def get_fitness_data_by_time(self, key="weight"):
            raise RuntimeError("502 Bad Gateway")

    monkeypatch.setattr(weight_sync, "XiaomiClient", BrokenXiaomi)
    config = {"xiaomi": {"username": "u1", "password": "pw"}}
    report = weight_sync.run_weight_step(config, FakeGarmin())
    assert report["fetched"] == 0
    assert report["pushed"] == []
    assert "502" in report["errors"][0]["error"]
