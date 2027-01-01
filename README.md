# garmin-icu-sync

Garmin → Intervals.icu Wellness 补充同步。把 Garmin 有、而 ICU Wellness 恒空的字段按天补写进去：

| ICU Wellness 字段 | 来源（Garmin） |
|---|---|
| `respiration` | 睡眠呼吸率均值（`avgSleepRespirationValue`） |
| `readiness` | 训练准备度分数 0-100（当天无数据则跳过） |
| `avgSleepingHR` | 睡眠平均心率（`dailySleepDTO.avgHeartRate`） |
| `weight` / `bodyFat` | 体重体成分（`get_body_composition`，克→kg） |

另外可选（`--xiaomi-sync`）：**小米秤 → Garmin** 体重推送（移植自 garmin-weight-sync，用 `add_body_composition` 上传，按时间戳去重、单条失败不中断）。完整链路：小米秤 → Garmin → ICU。

另外可选（`--mywhoosh-sync`）：**Strava（MyWhoosh）→ Garmin** 活动补传。走 Strava 网页 cookie 通道（与 zwift-offline 同一套 `_strava4_session` 链路，Strava API v3 不提供原始文件下载），按活动页设备名挑出 MyWhoosh 活动，下载原始 FIT 用 `import_activity` 导入 Garmin 并按 Strava 标题改名。详见下文「MyWhoosh → Garmin」。

只发目标字段，ICU 端是 merge 语义：`restingHR/hrv/sleepSecs/steps` 等已有数据源覆盖的字段一律不碰。默认回看 7 天（含今天），重复跑幂等。

## 安装

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## 配置

```bash
cp config.example.json config.json
```

填入 Garmin 账号（`garmin.email/password/domain`，国内账号 domain 填 `CN`）与 Intervals.icu 凭据（设置 → 开发者设置里的 `user_id` 和 `api_key`）。跑 `--xiaomi-sync` 还需 `xiaomi` 段（小米账号 + `model` + 登录 `token`，token 会自动刷新写回）。跑 `--mywhoosh-sync` 还需 `strava.cookie` 与可选的 `mywhoosh` 段（`keywords` 默认 `["mywhoosh"]`、`days` 默认 7、`limit` 默认 20）。`config.json` 已 gitignore，**账号信息一律只留在本地，不入仓库**。

## 用法

```bash
# 试跑：只取数不写入
.venv/bin/python -m src.main --dry-run

# 同步最近 7 天（默认，天数可在 config 的 sync.days 配）
.venv/bin/python -m src.main

# 先跑小米秤 → Garmin，再同步 ICU（完整链路）
.venv/bin/python -m src.main --xiaomi-sync

# Strava（MyWhoosh）→ Garmin 活动补传
.venv/bin/python -m src.main --mywhoosh-sync --dry-run

# 指定回看天数 / 配置文件
.venv/bin/python -m src.main --days 3 --config config.json
```

退出码：0 成功；1 配置错误、Garmin 登录失败或任一天处理失败（失败明细打 stderr）。

## MyWhoosh → Garmin

MyWhoosh 只自动上传到 Strava，Garmin 侧靠这条链路补齐。

- **cookie**：浏览器登录 strava.com → DevTools → Application → Cookies → 复制 `_strava4_session` 的值，填进 `config.json` 的 `strava.cookie`（与 zwift-offline 的 `storage/1/strava4_session.txt` 同一个值）。Strava 会在使用中轮换 cookie，run 结束会回写 `config.json`；失效时 run 报 `Strava cookie 已失效`，重新取一次更新 `CONFIG_JSON` secret 即可。
- **识别**：按活动页的设备名（`device spans8` 区块，如 `MyWhoosh` / `Zwift` / `Garmin Forerunner 255`）判断，标题含关键词兜底。设备名比标题可靠——MyWhoosh 活动常被改名（如 `Stage 1: Specialized Mission`），标题里并没有 MyWhoosh。
- **判重**：已同步的 Strava activity id 记在 `data/mywhoosh_state.json`；Garmin 已有同起点（本地时间差 ≤5 分钟）且时长相近的活动也跳过；Garmin 返回 duplicate 同样按已存在处理。
- **上传**：`import_activity`（import 语义，不会被 Garmin 回推到 Strava 造成循环重复），导入后按 Strava 活动名改标题。首次使用前需在 Garmin Connect 网页同意过上传条款（DI_CONNECT_UPLOAD），否则 run 会报「未授予上传同意」。
- **限制**：Garmin 对第三方导入的 FIT 不计训练负荷（官方设计如此，只有 Garmin 设备或 Zwift 等认证伙伴才计），活动会正常出现在训练历史里，含功率/心率/踏频曲线，但不进 Training Load / Training Status。

## 定时（GitHub Actions）

`.github/workflows/daily-sync.yml` 每日 09:30 北京时间（cron `30 1 * * *` UTC）自动跑全链路 `--xiaomi-sync`。GitHub schedule 触发有 10～30 分钟抖动，对按天幂等同步无影响。登录态（Garmin tokenstore + 小米 token）经 `actions/cache` 跨 run 复用，失效自动回退密码登录。

`.github/workflows/mywhoosh-sync.yml` 每日 10:20 北京时间（cron `20 2 * * *` UTC，与 daily-sync 错开）跑 `--mywhoosh-sync`。缓存 Garmin tokenstore、Strava cookie（`data/strava_cookie.txt`）与 `data/mywhoosh_state.json`（已同步的 Strava activity id），cookie 轮换后回存复用。

**一次性配置**：repo Settings → Secrets and variables → Actions 新建 `CONFIG_JSON`，值为整份 `config.json` 内容：

```bash
gh secret set CONFIG_JSON < config.json
```

**手动触发**：Actions 页 `daily-sync` → Run workflow，`days` 填补跑天数（如 30），勾 `dry_run` 试跑不写入。日志看 run 输出（失败会红灯并邮件通知）。

注意两点：

- **小米 token 失效无自动兜底**（只实现了 token 登录）：run 红灯且 stderr 有 xiaomi 登录失败时，重取 token 更新 `CONFIG_JSON` secret 即恢复。
- **Strava cookie 失效无自动兜底**（CI 里没有浏览器登录态）：`mywhoosh-sync` 红灯且 stderr 有 `Strava cookie 已失效` 时，浏览器重新登录 strava.com 取 `_strava4_session`，更新 `CONFIG_JSON` secret 里的 `strava.cookie`。
- **public 仓库 60 天无 commit 活动会被 GitHub 自动停用 scheduled workflow**：收到停用邮件后到 Actions 页重新启用，再手动 dispatch 传大 `days` 补跑即可（Garmin 侧数据都在，补得回来）。

本机 crontab 的旧定时行已弃用，应从 `crontab -e` 中删除。

## 开发

pytest 全 mock，不打真实网络：

```bash
.venv/bin/python -m pytest -v
```

设计文档见 `docs/superpowers/specs/`，实现计划见 `docs/superpowers/plans/`。
