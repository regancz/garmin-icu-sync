"""iGPSPORT 活动读取与上传（官方网页版导入接口）。"""

import time

import requests

BASE_URL = "https://prod.zh.igpsport.com"
LIST_URL = f"{BASE_URL}/service/web-gateway/web-analyze/activity/queryMyActivity"
SIGNED_URL = f"{BASE_URL}/service/sportg/third-party-server/oss/getSignedUrl"
UPLOAD_URL = f"{BASE_URL}/service/web-gateway/web-analyze/activity/uploadByOss"
LOGIN_URL = f"{BASE_URL}/service/auth/account/login"


class IgpError(Exception):
    """iGPSPORT 接口调用失败。"""


def _safe_json(response) -> dict:
    try:
        data = response.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _text(response) -> str:
    return (getattr(response, "text", "") or "")[:200]


def sniff_extension(data: bytes) -> str:
    """iGPSPORT 按扩展名决定解析方式，与真实内容不一致会被静默丢弃。"""
    if b".FIT" in data[:16]:
        return ".fit"
    if b"TrainingCenterDatabase" in data[:512]:
        return ".tcx"
    if b"<gpx" in data[:512]:
        return ".gpx"
    return ".fit"


class IgpWriter:
    """登录、读活动列表、按官方签名地址直传活动文件。

    上传三步：getSignedUrl → PUT 签名地址（不能带 Content-Type）→ uploadByOss 通知。
    uploadByOss 是异步的，只代表入队，是否入库要用 verify_uploaded 轮询确认。
    """

    def __init__(
        self,
        username: str,
        password: str,
        access_token: str | None = None,
        session=None,
    ):
        self.username = username
        self.password = password
        self.session = session if session is not None else requests
        self.access_token = access_token or ""
        if not self.access_token or not self._token_ok():
            self.access_token = self._login()

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Origin": "https://app.igpsport.cn",
            "Referer": "https://app.igpsport.cn/",
            "Accept": "application/json, text/plain, */*",
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "timezone": "Asia/Shanghai",
            "qiwu-app-version": "1.0.0",
        }

    def _token_ok(self) -> bool:
        try:
            response = self.session.get(
                LIST_URL,
                params={"pageNo": 1, "pageSize": 1, "reqType": 0, "sort": 1},
                headers=self._headers(),
                timeout=15,
            )
        except Exception:
            return False
        return response.status_code == 200 and _safe_json(response).get("code") == 0

    def _login(self) -> str:
        if not self.username or not self.password:
            raise IgpError("iGPSPORT 用户名/密码未配置")
        response = self.session.post(
            LOGIN_URL,
            json={"username": self.username, "password": self.password, "appId": "igpsport-web"},
            headers={
                "Content-Type": "application/json",
                "Origin": "https://app.igpsport.cn",
                "Referer": "https://app.igpsport.cn/",
                "User-Agent": "Mozilla/5.0",
            },
            timeout=30,
        )
        if response.status_code != 200:
            raise IgpError(f"iGPSPORT 登录失败 HTTP {response.status_code}: {_text(response)}")
        body = _safe_json(response)
        if body.get("code") != 0:
            raise IgpError(f"iGPSPORT 登录失败: {body.get('message')}")
        token = (body.get("data") or {}).get("access_token")
        if not token:
            raise IgpError("iGPSPORT 登录响应缺少 access_token")
        return token

    def fetch_all_activities(self) -> list[dict]:
        """分页拉全量活动，用于判断哪些 Garmin 活动还没同步过来。"""
        activities: list[dict] = []
        page = 1
        while True:
            response = self.session.get(
                LIST_URL,
                params={"pageNo": page, "pageSize": 50, "reqType": 0, "sort": 1},
                headers=self._headers(),
                timeout=30,
            )
            if response.status_code != 200:
                raise IgpError(f"读取活动列表失败 HTTP {response.status_code}: {_text(response)}")
            body = _safe_json(response)
            if body.get("code") != 0:
                raise IgpError(f"读取活动列表失败: {body.get('message')}")
            data = body.get("data") or {}
            rows = data.get("rows") or []
            if not rows:
                break
            activities.extend(rows)
            if page >= (data.get("totalPage") or 0):
                break
            page += 1
            time.sleep(0.2)
        return activities

    def find_by_marker(self, marker: str) -> list[dict]:
        """按标题关键词搜索，返回标题含 marker 的活动。"""
        response = self.session.get(
            LIST_URL,
            params={"pageNo": 1, "pageSize": 20, "reqType": 0, "sort": 1, "title": marker},
            headers=self._headers(),
            timeout=20,
        )
        if response.status_code != 200:
            return []
        body = _safe_json(response)
        if body.get("code") != 0:
            return []
        rows = (body.get("data") or {}).get("rows") or []
        return [row for row in rows if marker in (row.get("title") or "")]

    def upload_file(self, path: str, file_name: str) -> None:
        """上传活动文件；成功只代表服务端已入队。"""
        with open(path, "rb") as f:
            data = f.read()
        signed_url, oss_id = self._get_signed_url(sniff_extension(data))
        # 签名地址绑定了 Content-Type 校验，带头会 403 SignatureDoesNotMatch
        response = self.session.put(signed_url, data=data, timeout=180)
        if response.status_code not in (200, 204):
            raise IgpError(f"直传签名地址失败 HTTP {response.status_code}: {_text(response)}")
        response = self.session.post(
            UPLOAD_URL,
            json={"fileName": file_name, "ossName": oss_id},
            headers={**self._headers(), "Content-Type": "application/json"},
            timeout=30,
        )
        if response.status_code != 200:
            raise IgpError(f"uploadByOss 失败 HTTP {response.status_code}: {_text(response)}")
        body = _safe_json(response)
        if body.get("code") != 0:
            raise IgpError(f"uploadByOss 拒绝: code={body.get('code')} msg={body.get('message')}")

    def _get_signed_url(self, ext: str) -> tuple[str, str]:
        response = self.session.get(
            SIGNED_URL, params={"fileExtension": ext}, headers=self._headers(), timeout=30
        )
        if response.status_code != 200:
            raise IgpError(f"getSignedUrl 失败 HTTP {response.status_code}: {_text(response)}")
        body = _safe_json(response)
        if body.get("code") != 0:
            raise IgpError(f"getSignedUrl 拒绝: code={body.get('code')} msg={body.get('message')}")
        data = body.get("data") or {}
        signed_url, oss_id = data.get("signedUrl"), data.get("ossId")
        if not signed_url or not oss_id:
            raise IgpError("getSignedUrl 未返回 signedUrl/ossId")
        return signed_url, oss_id

    def verify_uploaded(self, marker: str, max_wait_sec: int = 90) -> list[dict]:
        """轮询确认活动已入库，返回标题含 marker 的活动。"""
        deadline = time.time() + max_wait_sec
        while True:
            try:
                hits = self.find_by_marker(marker)
            except Exception:
                hits = []
            if hits:
                return hits
            if time.time() >= deadline:
                return []
            time.sleep(3)
