# Garmin → Intervals.icu Wellness 补充同步 — 设计

日期：2026-12-08 ｜ 状态：待批准

## 意图与背景

ICU（Intervals.icu）的 Wellness 已有大部分 Garmin 数据在流入（近 38 天覆盖率：`restingHR/hrv/sleepSecs/sleepScore/sleepQuality/steps` 100%，`spO2` 34/38、`floorsClimbed` 31/38、`weight/bodyFat/vo2max` 与称重/跑步天数一致），但以下字段**恒为空**：

| ICU Wellness 字段 | Garmin 侧数据 | 可得性 |
|---|---|---|
| `respiration` | 每日呼吸率均值 | 确定可得 |
| `readiness` | 训练准备度分数（0-100） | 确定可得（部分天数 Garmin 自己也没有） |
| `avgSleepingHR` | 睡眠平均心率 | 视数据源而定，可得则同步 |

本工具每日把这些字段补写进 ICU Wellness，其余字段不碰。

### 排查事实（2026-12-08 实测）

- ICU API read/write 均可用（Basic auth，用户名固定 `API_KEY`）；`PUT /athlete/0/wellness/{date}` 是 **merge 语义**（只发的字段才变，null 会被忽略）。
- 本地定时任务：crontab 每日 10:00 跑 `garmin-weight-sync`（小米秤 → Garmin 体重），launchd 每日 4:00 跑 FitSync（Strava → IGPSport）。**没有任何本地脚本直接写 ICU**。
- ICU 的活动来源是 STRAVA（API `source=STRAVA`），Wellness 由 ICU 网页端连接填充。

## 目标

- 每日把 Garmin 的 `respiration`、`readiness`（以及可得时 `avgSleepingHR`）写入 ICU Wellness。
- 幂等、可重跑；默认回看 7 天（覆盖手表延迟上传）。
- 失败可见：日志 + 非零退出码。

## 非目标

- 不重写 ICU 已有数据源覆盖的字段（`restingHR/hrv/sleep*/steps/spO2/floorsClimbed/weight/bodyFat/vo2max`）。
- 不做活动同步（FitSync 的职责）；不做计划训练（Events）同步。
- 不做 GUI、多用户。

## 反目标（做出来也算失败）

- 全量 PUT 整条 wellness 记录（即使 merge 已验证，也只发目标字段，把误伤风险压到零）。
- 把 Body Battery / Stress / 睡眠分期等塞进 `comments` 污染数据。

## 约束

- 账号复用：Garmin 账号参考 `garmin-weight-sync/users.json` 的 `garmin` 段；ICU 凭据参考 `FitSync/.app_config.json` 的 `intervals_icu` 段。凭据放本仓库 `config.json`（gitignore），不入库。
- 运行环境：macOS，crontab 每日定时（跟随 garmin-weight-sync 的模式）。
- 提交身份：GitHub 账号（regancz）。
- 开发方式：TDD（pytest，外部 HTTP 全 mock）。

## 备选方案

1. **独立小仓库 + cron（选定）**：与 garmin-weight-sync 同模式，职责单一，挂了不影响其他同步。
2. 并入 garmin-weight-sync：那是 fork 的上游项目，主题是体重，塞 wellness 会弄脏 diff、难跟上游。
3. 并入 FitSync：FitSync 是活动文件同步器 + 交互式 CLI，定位不同，耦合改动面大。

## 设计（方案 1）

- Python 3 + requests + garminconnect（取数接口以库为准，缺口字段直接调 Garmin REST 端点，数据形状可参考 Garmin MCP 的返回）。
- 结构：
  - `src/garmin_reader.py` — 按日期取 respiration / readiness / 睡眠心率；
  - `src/icu_writer.py` — `PUT /athlete/0/wellness/{date}`，payload 只含目标字段；
  - `src/sync.py` — 窗口内逐日：取数 → 映射 → 写入，全空日跳过；
  - `src/main.py` — CLI：`--config --days --dry-run`。
- 字段映射：`respiration` ← 每日呼吸率均值；`readiness` ← training readiness score（当天没有则跳过）；`avgSleepingHR` ← 睡眠平均心率（可得才写）。
- 配置 `config.json`（gitignore）：`{ "garmin": {...}, "intervals_icu": {...}, "sync": { "days": 7 } }`。
- 调度：crontab 每日 09:30（错开 10:00 的体重同步），日志写 `data/cron.log`。
- 测试（TDD 顺序）：字段映射、窗口回看、空值跳过、payload 只含目标字段、dry-run 不发请求；HTTP 全 mock。

## 留给实现者

- garminconnect 对 respiration / readiness 的具体 API 名；不支持时改走 Garmin 原始端点。
- `avgSleepingHR` 是否可得；不可得则该字段留空，不阻塞发布。

---

## v2 变更（2026-12-08，用户追加需求）

1. **小米秤 → Garmin 体重同步移植**（自 garmin-weight-sync，去 GUI/FIT 生成，改用 garminconnect `add_body_composition`）：`src/xiaomi_client.py`（vendored，带出处）、`src/xiaomi_reader.py`、`src/weight_sync.py`，CLI 开关 `--xiaomi-sync`。按 UTC 时间戳去重（Garmin `timestampGMT` 口径），单条失败不中断，token 自动刷新写回 config。
2. **Garmin 体重/体脂补写 ICU**（`weight`、`bodyFat`）：即使 ICU 自动流存在也自持保证（实测自动流确实在——ICU 体重值与 Garmin 一致——但机制不受控）。来源统一为 Garmin `get_body_composition`（克→kg）。
3. 原"非目标：不重写 weight/bodyFat"条款由用户需求显式覆盖；merge 语义 + 同源数值，幂等无冲突。账号信息（Garmin/小米/ICU）一律只在本地 `config.json`，不入仓库。
