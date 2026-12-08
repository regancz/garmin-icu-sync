"""小米体重秤数据读取：token 登录 + 记录拉取。"""

from src.xiaomi_client import unmarshal_fitness_data


class XiaomiReader:
    def __init__(self, client, model: str = "yunmai.scales.ms103"):
        self.client = client
        self.model = model

    def login(self, token: dict | None) -> dict | None:
        """用保存的 token 登录；返回刷新后的新 token（无变化返回 None）。"""
        if not token:
            return None
        self.client.set_credentials(
            user_id=token["userId"],
            ssecurity_encoded=token.get("ssecurity"),
            pass_token=token["passToken"],
        )
        return self.client.login_from_token() or None

    def fetch_weights(self) -> list:
        """取体重记录；新接口失败/为空时回退旧接口。过滤无体重的记录。"""
        try:
            weights = self.client.get_model_weights(self.model) or []
        except Exception:
            weights = []
        if not weights:
            raw = self.client.get_fitness_data_by_time(key="weight")
            weights = unmarshal_fitness_data(raw) or []
        return [w for w in weights if w.get("Weight")]
