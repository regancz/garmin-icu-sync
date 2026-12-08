from src.xiaomi_reader import XiaomiReader

FITNESS_RAW = [{
    "sid": "s1",
    "key": "weight",
    "time": 1577921704,
    "value": '{"weight": 71.0, "bmi": 22.5, "body_fat_rate": 15.5, "moisture_rate": 62.0, '
             '"bone_mass": 3.1, "ma": 30, "muscle_rate": 45.8, "visceral_fat": 3, '
             '"basal_metabolism": 1650, "sbc": 80}',
    "zone_offset": 28800,
    "update_time": 1577921800,
    "zone_name": "Asia/Shanghai",
}]

MODEL_WEIGHTS = [{"Date": "2020-01-02 07:35:04", "Timestamp": 1577921704.0, "Weight": 71.0}]


class FakeXiaomi:
    def __init__(self, new_token=None, model_weights=None, model_error=None, fitness_raw=None):
        self._new_token = new_token
        self._model_weights = model_weights
        self._model_error = model_error
        self._fitness_raw = fitness_raw
        self.creds = None

    def set_credentials(self, user_id, ssecurity_encoded, pass_token):
        self.creds = {"user_id": user_id, "ssecurity": ssecurity_encoded, "pass_token": pass_token}

    def login_from_token(self):
        return self._new_token

    def get_model_weights(self, model):
        if self._model_error is not None:
            raise self._model_error
        return self._model_weights

    def get_fitness_data_by_time(self, key="weight"):
        return self._fitness_raw


def test_login_sets_credentials_and_returns_refresh():
    fake = FakeXiaomi(new_token={"userId": 2, "passToken": "t2", "ssecurity": "s2"})
    reader = XiaomiReader(fake, model="m1")
    refreshed = reader.login({"userId": 1, "passToken": "t1", "ssecurity": "s1"})
    assert fake.creds == {"user_id": 1, "ssecurity": "s1", "pass_token": "t1"}
    assert refreshed == {"userId": 2, "passToken": "t2", "ssecurity": "s2"}


def test_login_without_token_returns_none():
    fake = FakeXiaomi()
    assert XiaomiReader(fake).login(None) is None
    assert fake.creds is None


def test_fetch_prefers_model_weights():
    reader = XiaomiReader(FakeXiaomi(model_weights=list(MODEL_WEIGHTS)), model="m1")
    assert reader.fetch_weights() == MODEL_WEIGHTS


def test_fetch_falls_back_to_fitness_api():
    fake = FakeXiaomi(model_error=RuntimeError("502"), fitness_raw=list(FITNESS_RAW))
    weights = XiaomiReader(fake).fetch_weights()
    assert len(weights) == 1
    assert weights[0]["Weight"] == 71.0
    assert weights[0]["BodyFat"] == 15.5


def test_fetch_filters_zero_weight():
    reader = XiaomiReader(FakeXiaomi(model_weights=[{"Date": "x", "Timestamp": 1.0, "Weight": 0.0}]))
    assert reader.fetch_weights() == []
