# Garmin → ICU Wellness 补充同步 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 每日把 Garmin 的 `respiration`、`readiness`（可得时 `avgSleepingHR`）补写进 Intervals.icu Wellness，只发目标字段，幂等可重跑。

**Architecture:** 三个薄层：`garmin_reader`（garminconnect 取数 + 纯函数解析）→ `sync`（回看窗口逐日编排）→ `icu_writer`（ICU REST merge 写入）。`main` 负责 CLI 与装配。单元测试全部 mock 外部调用，真实调用只发生在最后的实跑验证。

**Tech Stack:** Python 3 + requests + garminconnect + pytest（仓库本地 `.venv`）

**Spec:** `docs/superpowers/specs/2026-12-08-garmin-icu-wellness-sync-design.md`

## Global Constraints

- 目标字段名严格为 `respiration`、`readiness`、`avgSleepingHR`（ICU Wellness API 字段名），payload 里绝不出现其他字段、绝不发 null。
- 回看窗口默认 `days=7`，含今天（今天 + 前 6 天），日期格式 `YYYY-MM-DD`。
- ICU 写入走 `PUT /athlete/{user_id}/wellness/{date}`（merge 语义），Basic auth 用户名固定字面量 `API_KEY`。
- 单元测试禁止真实网络调用（Garmin/ICU 全 mock）；真实调用只允许在 Task 6 实跑验证。
- 凭据放 `config.json`，已 gitignore，任何提交不得包含凭据。
- 提交身份 GitHub（regancz，全局 git config 已核对）；所有 commit message 以 `Co-Authored-By: Claude Code <noreply@anthropic.com>` 结尾。
- 每个行为任务先写失败测试再实现（TDD）。

## Review Focus

1. garminconnect 登录/会话失效时必须报错退出（码 1），不能静默产出全空结果 —— `test_main_returns_1_on_login_error`（Task 5）。
2. 窗口内单日取数或写入失败不能中断其余日期 —— `test_reader_error_recorded_and_sync_continues`、`test_writer_error_recorded_and_sync_continues`（Task 4）。
3. 窗口边界含今天、按本地日期生成 `YYYY-MM-DD` 序列 —— `test_window_includes_today_and_lookback`（Task 4）。
4. Garmin 当天缺 readiness（或缺任一字段）时只发其余字段，缺的键不出现在 payload —— `test_build_payload_omits_missing_readiness`（Task 3）。
5. config 缺字段/空值必须在任何联网动作前抛 `ConfigError` —— `test_missing_api_key_raises_config_error`、`test_missing_garmin_email_raises_config_error`（Task 1）。

---

### Task 1: 脚手架 + 配置加载 + 数据形状探测

**Files:**
- Create: `.gitignore`、`requirements.txt`、`pytest.ini`、`config.example.json`、`config.json`（不入库）、`src/__init__.py`、`src/config.py`、`tests/test_config.py`、`scripts/probe_garmin.py`（探测用，一次性）、`tests/fixtures/garmin_respiration.json`、`tests/fixtures/garmin_readiness.json`、`tests/fixtures/garmin_sleep.json`

**Interfaces:**
- Produces: `load_config(path: str) -> dict`，返回形状 `{"garmin": {"email": str, "password": str, "domain": str}, "intervals_icu": {"user_id": str, "api_key": str}, "sync": {"days": int}}`（`sync.days` 缺省补 7）；配置问题抛 `ConfigError(ValueError)`，消息说明缺哪个键。`tests/fixtures/garmin_*.json` = garminconnect 真实返回的原始 payload（后续任务的解析依据）。

- [ ] **Step 1: 搭脚手架**

创建 `.gitignore`（内容含 `.venv/`、`config.json`、`data/`、`__pycache__/`、`*.pyc`）、`requirements.txt`（`requests`、`garminconnect`、`pytest`）、`pytest.ini`（`[pytest]` + `testpaths = tests` + `pythonpath = .`）、`config.example.json`（上面 Interfaces 的形状，值填占位串）、`src/__init__.py`（空文件）。运行 `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`，然后 `.venv/bin/python -m pytest` 期望收集 0 项。

- [ ] **Step 2: 生成 config.json（account 信息参考既有仓库）**

从 `garmin-weight-sync/users.json` 的 `users[0].garmin` 段（email/password/domain）与 `FitSync/.app_config.json` 的 `intervals_icu` 段（user_id/api_key）生成仓库根目录 `config.json`，外加 `"sync": {"days": 7}`。运行 `.venv/bin/python -c "import json;print(sorted(json.load(open('config.json'))))"` 期望 `['garmin', 'intervals_icu', 'sync']`。

- [ ] **Step 3: 写失败测试**

```python
# tests/test_config.py
import pytest
from src.config import load_config, ConfigError

VALID = {
    "garmin": {"email": "a@b.c", "password": "pw", "domain": "COM"},
    "intervals_icu": {"user_id": "i1", "api_key": "k1"},
    "sync": {"days": 7},
}

def test_load_config_returns_validated_shape(tmp_path): ...
    # 写入 VALID，assert load_config 返回与输入一致，且 sync["days"] == 7

def test_days_defaults_to_7_when_sync_missing(tmp_path): ...
    # 去掉 "sync" 键，assert 返回的 sync == {"days": 7}

def test_missing_file_raises_config_error(tmp_path): ...
    # assert pytest.raises(ConfigError)

def test_missing_api_key_raises_config_error(tmp_path): ...
    # intervals_icu.api_key 置 ""，assert ConfigError 且消息含 "api_key"

def test_missing_garmin_email_raises_config_error(tmp_path): ...
    # 删除 garmin.email，assert ConfigError 且消息含 "email"
```

- [ ] **Step 4: 运行测试确认失败**

Run: `.venv/bin/python -m pytest tests/test_config.py -v`
Expected: FAIL（`ModuleNotFoundError: No module named 'src.config'`）

- [ ] **Step 5: 实现 `src/config.py`**

`class ConfigError(ValueError)`；`load_config(path: str) -> dict`：文件不存在/非 JSON/键缺失或空串都抛 `ConfigError`（消息带键名），`sync` 整段缺失时补 `{"days": 7}`。校验键：`garmin.email`、`garmin.password`、`garmin.domain`、`intervals_icu.user_id`、`intervals_icu.api_key`。

- [ ] **Step 6: 运行测试确认通过**

Run: `.venv/bin/python -m pytest tests/test_config.py -v`
Expected: PASS（5 个）

- [ ] **Step 7: 探测 garminconnect 真实返回（一次性 spike，只读）**

写 `scripts/probe_garmin.py`：读 `config.json`，用 garminconnect 登录（`domain=="CN"` → `is_cn=True`），对昨天一天分别调用取数（respiration / readiness / sleep；方法名以库实际为准，库缺失的走 `client.connectapi(...)` 原始端点），把三个原始 JSON 各存一份到 `tests/fixtures/garmin_respiration.json`、`garmin_readiness.json`、`garmin_sleep.json`（取不到的存 `null` 并在 stdout 说明）。运行脚本，确认三个文件存在，并把每个 fixture 里目标数值所在的**键路径**和**具体数值**记下来（Task 2 测试要用）：呼吸率日均、readiness 分数（0-100）、睡眠平均心率（若 payload 里根本没有这个概念，记为"不可得"）。

- [ ] **Step 8: Commit**

```bash
git add -A
git commit -m "feat: 项目脚手架、配置加载与 Garmin 数据形状探测

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 2: garmin_reader（解析 + 取数封装）

**Files:**
- Create: `src/garmin_reader.py`
- Test: `tests/test_garmin_reader.py`

**Interfaces:**
- Consumes: Task 1 的 `tests/fixtures/garmin_*.json` 真实形状。
- Produces:
  - `parse_respiration(raw: dict | None) -> float | None` —— 日均呼吸率
  - `parse_readiness(raw: dict | None) -> int | None` —— 0-100 分数
  - `parse_avg_sleeping_hr(raw: dict | None) -> float | None` —— 睡眠平均心率，不可得恒返回 `None`
  - `class GarminReader:` `__init__(self, client)`（client 为 garminconnect.Garmin 同型对象）；`get_day_metrics(self, date: str) -> dict` → `{"respiration": float | None, "readiness": int | None, "avgSleepingHR": float | None}`。数据缺失（空 payload/字段缺）→ 该项 `None`；client 抛异常 → 原样上抛（由 Task 4 收集）。

- [ ] **Step 1: 写失败测试**

```python
# tests/test_garmin_reader.py
import json, pytest
from src.garmin_reader import parse_respiration, parse_readiness, parse_avg_sleeping_hr, GarminReader

FIX = "tests/fixtures/"  # json.load(open(FIX + "garmin_respiration.json")) 等

def test_parse_respiration_from_fixture(): ...
    # assert parse_respiration(fixture) == <fixture 中的呼吸率日均具体数值>
def test_parse_readiness_from_fixture(): ...
    # assert parse_readiness(fixture) == <fixture 中 readiness 具体数值>
def test_parse_avg_sleeping_hr_from_fixture(): ...
    # 可得：== 具体数值；不可得：is None（按 Step 7 探测结论二选一，另一个用例用内联 dict 补）
def test_parse_handles_none_and_empty(): ...
    # 三个 parse_* 对 None / {} 均返回 None
class FakeClient:  # 方法返回预置 dict，可配置抛异常
    ...
def test_get_day_metrics_maps_all_fields(): ...
    # FakeClient 三方法返回 fixture，assert 返回 dict 三个键齐全、值与 parse 结果一致
def test_get_day_metrics_missing_data_returns_nones(): ...
    # FakeClient 返回 {} / None，assert 三项均 None
def test_get_day_metrics_propagates_client_error(): ...
    # FakeClient 某方法抛 RuntimeError，assert get_day_metrics 上抛
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv/bin/python -m pytest tests/test_garmin_reader.py -v`
Expected: FAIL（`ModuleNotFoundError: No module named 'src.garmin_reader'`）

- [ ] **Step 3: 实现 `src/garmin_reader.py`**

三个 `parse_*` 为纯函数，键路径以 Task 1 记录的 fixture 为准；`GarminReader.get_day_metrics` 对每个字段单独调 client（方法名以 Task 1 探测到的为准，只允许在本文件改调用处）并各自走对应 `parse_*`，空/缺 → `None`，client 异常上抛。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv/bin/python -m pytest tests/test_garmin_reader.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/garmin_reader.py tests/test_garmin_reader.py
git commit -m "feat: Garmin 每日指标读取与解析

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 3: icu_writer（payload 构造 + merge 写入）

**Files:**
- Create: `src/icu_writer.py`
- Test: `tests/test_icu_writer.py`

**Interfaces:**
- Consumes: Task 2 的 `get_day_metrics` 返回键（`respiration`/`readiness`/`avgSleepingHR`）。
- Produces:
  - `build_payload(metrics: dict) -> dict` —— 只保留非 None 的目标字段；全空 → `{}`；键名严格 `respiration`、`readiness`、`avgSleepingHR`。
  - `class IcuWriter:` `__init__(self, user_id: str, api_key: str, session=None, base_url: str = "https://intervals.icu/api/v1")`（session 缺省用 `requests`）；`put_day(self, date: str, payload: dict) -> dict` —— `PUT {base_url}/athlete/{user_id}/wellness/{date}`，body 为 `{"id": date, **payload}`，auth `("API_KEY", api_key)`，timeout 30，返回响应 JSON；HTTP >= 400 或网络异常抛 `IcuError(Exception)`。
  - `class IcuError(Exception)`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_icu_writer.py
import pytest
from src.icu_writer import build_payload, IcuWriter, IcuError

def test_build_payload_keeps_all_three(): ...
    # {"respiration": 15.3, "readiness": 62, "avgSleepingHR": 52.5} == 原样三键
def test_build_payload_omits_missing_readiness(): ...
    # {"respiration": 15.3, "readiness": None, "avgSleepingHR": 52.5} == 只有 respiration、avgSleepingHR
def test_build_payload_empty_when_all_none(): ...
    # 三项 None == {}
class FakeResponse:
    def __init__(self, status_code, data): ...
    def json(self): ...
class FakeSession:
    # 记录 put() 的 url/json/auth/timeout，返回预置 FakeResponse；可配置抛异常
    ...
def test_put_day_url_auth_and_body(): ...
    # session 断言 url == ".../athlete/i1/wellness/2026-12-08"、auth == ("API_KEY", "k1")、json == {"id": "2026-12-08", "readiness": 62}、timeout == 30
def test_put_day_returns_json(): ...
def test_put_day_raises_icu_error_on_400(): ...
    # FakeResponse(400, {"error": "bad"}) -> pytest.raises(IcuError)
def test_put_day_raises_icu_error_on_network_error(): ...
    # session.put 抛 OSError -> pytest.raises(IcuError)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv/bin/python -m pytest tests/test_icu_writer.py -v`
Expected: FAIL（`ModuleNotFoundError: No module named 'src.icu_writer'`）

- [ ] **Step 3: 实现 `src/icu_writer.py`**

按 Interfaces 实现；`build_payload` 用固定目标键元组 `("respiration", "readiness", "avgSleepingHR")` 遍历取非 None 值，天然保证不混入其他键。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv/bin/python -m pytest tests/test_icu_writer.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/icu_writer.py tests/test_icu_writer.py
git commit -m "feat: ICU Wellness merge 写入与 payload 构造

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 4: sync（窗口编排）

**Files:**
- Create: `src/sync.py`
- Test: `tests/test_sync.py`

**Interfaces:**
- Consumes: `GarminReader.get_day_metrics(date: str) -> dict`（Task 2）、`build_payload(metrics) -> dict` 与 `IcuWriter.put_day(date, payload)`（Task 3）。
- Produces: `run_sync(reader, writer, days: int, today: datetime.date | None = None, dry_run: bool = False) -> dict`，返回
  `{"processed": [str], "written": [str], "skipped": [str], "errors": [{"date": str, "error": str}], "payloads": {date: payload}}`
  —— `processed` 为窗口内全部日期（升序，含今天）；`skipped` 为 payload 为空的日期；`payloads` 为全部非空日期的 payload（dry_run 也填）；`written` 仅真实写入成功的日期；单日 reader/writer 异常进 `errors` 并继续下一天。

- [ ] **Step 1: 写失败测试**

```python
# tests/test_sync.py
import datetime
from src.sync import run_sync

class FakeReader:  # 预置 {date: metrics}，可对指定 date 抛异常
    ...
class FakeWriter:  # 记录 put_day 调用，可对指定 date 抛 Exception
    ...

def test_window_includes_today_and_lookback(): ...
    # days=3, today=date(2026,12,8) -> processed == ["2026-12-06","2026-12-07","2026-12-08"]
def test_writes_days_with_data_and_skips_empty(): ...
    # 两天有数据一天三项 None -> written 两个、skipped 一个、payloads 两个
def test_payloads_contain_only_target_fields(): ...
    # metrics 含脏键 "stress": 1 -> payloads 的键集合 == {"respiration","readiness","avgSleepingHR"} ∩ 非 None
def test_dry_run_does_not_call_writer(): ...
    # dry_run=True -> writer.calls == []，written == []，payloads 仍有记录
def test_reader_error_recorded_and_sync_continues(): ...
    # 2026-12-07 取数抛异常 -> errors 含该日期，其余日期仍处理
def test_writer_error_recorded_and_sync_continues(): ...
    # put_day 对 2026-12-07 抛异常 -> errors 含该日期，written 不含它，其余照常
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv/bin/python -m pytest tests/test_sync.py -v`
Expected: FAIL（`ModuleNotFoundError: No module named 'src.sync'`）

- [ ] **Step 3: 实现 `src/sync.py`**

窗口 = `today - (days-1)` 到 `today` 共 `days` 天，日期串用 `date.isoformat()`；逐日 `get_day_metrics` → `build_payload` → 空则 skip；非空记录进 `payloads`，非 dry_run 才 `put_day` 进 `written`；每步独立 try/except 进 `errors`（`{"date": ..., "error": str(e)}`）后继续。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv/bin/python -m pytest tests/test_sync.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/sync.py tests/test_sync.py
git commit -m "feat: 回看窗口同步编排与错误隔离

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 5: main CLI 与装配

**Files:**
- Create: `src/main.py`
- Test: `tests/test_main.py`

**Interfaces:**
- Consumes: `load_config`（Task 1）、`GarminReader`（Task 2）、`IcuWriter`/`build_payload`（Task 3）、`run_sync`（Task 4）。
- Produces: `main(argv: list[str] | None = None) -> int`；参数 `--config`（默认 `config.json`）、`--days`（int，覆盖配置）、`--dry-run`（flag）。装配：`Garmin(email, password, is_cn=(domain == "CN"))` → `login()` → `GarminReader(client)`、`IcuWriter(user_id, api_key)`；`run_sync(reader, writer, days, dry_run=dry_run)`；stdout 打印一行汇总（written/skipped/errors 计数 + dry-run 标记）；`errors` 非空或 ConfigError/登录失败 → stderr 消息 + 返回 1，否则 0。

- [ ] **Step 1: 写失败测试**

```python
# tests/test_main.py
import pytest
from src import main as main_mod

def test_main_returns_0_on_success(tmp_path, monkeypatch): ...
    # monkeypatch main_mod.Garmin/GarminReader/IcuWriter/run_sync，run_sync 返回无 errors -> 0
def test_main_dry_run_flag_passes_through(monkeypatch): ...
    # 捕获 run_sync 的 dry_run 参数 == True
def test_main_days_flag_overrides_config(monkeypatch): ...
    # --days 3 -> run_sync 收到 days == 3
def test_main_returns_1_on_config_error(tmp_path, monkeypatch): ...
    # 缺配置文件 -> 1
def test_main_returns_1_on_login_error(monkeypatch): ...
    # Garmin().login() 抛异常 -> 1
def test_main_returns_1_when_errors_in_report(monkeypatch): ...
    # run_sync 返回 errors 非空 -> 1
def test_main_wiring_sets_is_cn_from_domain(monkeypatch): ...
    # domain "CN" -> 构造收到 is_cn=True；"COM" -> False
```

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv/bin/python -m pytest tests/test_main.py -v`
Expected: FAIL（`ModuleNotFoundError: No module named 'src.main'`）

- [ ] **Step 3: 实现 `src/main.py`**

按 Interfaces 实现；`from garminconnect import Garmin` 放模块级（便于 monkeypatch）；`if __name__ == "__main__": sys.exit(main())`。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv/bin/python -m pytest tests/test_main.py -v`
Expected: PASS

- [ ] **Step 5: 全量回归**

Run: `.venv/bin/python -m pytest -v`
Expected: PASS（全部用例）

- [ ] **Step 6: Commit**

```bash
git add src/main.py tests/test_main.py
git commit -m "feat: CLI 入口与模块装配

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```

---

### Task 6: README + crontab + 实跑验证

**Files:**
- Create/Modify: `README.md`

**Interfaces:**
- Consumes: 前面全部模块。
- Produces: README（安装、配置、CLI 用法、crontab 行）；crontab 新增一行；一次真实同步后的 ICU 数据核对记录（写进最终汇报，不入库）。

- [ ] **Step 1: 写 README**

安装（`python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`）、配置（复制 `config.example.json` → `config.json`）、CLI（`--config/--days/--dry-run`）、crontab 行：
`30 9 * * * cd /Users/charles/Project/Android/github/garmin-icu-sync && .venv/bin/python -m src.main --config config.json >> data/cron.log 2>&1`

- [ ] **Step 2: dry-run 实测（只读）**

Run: `.venv/bin/python -m src.main --dry-run --days 3`
Expected: 退出码 0；输出中的 payload 只含目标字段；stdout 有汇总行。

- [ ] **Step 3: 真实同步一次并核对**

Run: `.venv/bin/python -m src.main --days 3`，然后用 `config.json` 的凭据 GET `https://intervals.icu/api/v1/athlete/{user_id}/wellness?oldest=<窗口首日>&newest=<今天>`，核对目标日期的 `respiration`/`readiness`（`avgSleepingHR` 视可得性）已写入，且 `restingHR/hrv/sleepSecs` 等既有字段值未被改动。
Expected: 写入字段出现、既有字段不变。

- [ ] **Step 4: 安装 crontab**

把 README 中的 crontab 行追加进用户 crontab（保留原有 garmin-weight-sync 行），`crontab -l` 确认两行都在。
Expected: `crontab -l` 含 09:30 新行与原 10:00 行。

- [ ] **Step 5: Commit**

```bash
git add README.md
git commit -m "docs: 使用说明与 crontab 部署

Co-Authored-By: Claude Code <noreply@anthropic.com>"
```
