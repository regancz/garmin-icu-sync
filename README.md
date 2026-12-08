# garmin-icu-sync

Garmin → Intervals.icu Wellness 补充同步。把 Garmin 有、而 ICU Wellness 恒空的字段按天补写进去：

| ICU Wellness 字段 | 来源（Garmin） |
|---|---|
| `respiration` | 睡眠呼吸率均值（`avgSleepRespirationValue`） |
| `readiness` | 训练准备度分数 0-100（当天无数据则跳过） |
| `avgSleepingHR` | 睡眠平均心率（`dailySleepDTO.avgHeartRate`） |
| `weight` / `bodyFat` | 体重体成分（`get_body_composition`，克→kg） |

另外可选（`--xiaomi-sync`）：**小米秤 → Garmin** 体重推送（移植自 garmin-weight-sync，用 `add_body_composition` 上传，按时间戳去重、单条失败不中断）。完整链路：小米秤 → Garmin → ICU。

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

填入 Garmin 账号（`garmin.email/password/domain`，国内账号 domain 填 `CN`）与 Intervals.icu 凭据（设置 → 开发者设置里的 `user_id` 和 `api_key`）。跑 `--xiaomi-sync` 还需 `xiaomi` 段（小米账号 + `model` + 登录 `token`，token 会自动刷新写回）。`config.json` 已 gitignore，**账号信息一律只留在本地，不入仓库**。

## 用法

```bash
# 试跑：只取数不写入
.venv/bin/python -m src.main --dry-run

# 同步最近 7 天（默认，天数可在 config 的 sync.days 配）
.venv/bin/python -m src.main

# 先跑小米秤 → Garmin，再同步 ICU（完整链路）
.venv/bin/python -m src.main --xiaomi-sync

# 指定回看天数 / 配置文件
.venv/bin/python -m src.main --days 3 --config config.json
```

退出码：0 成功；1 配置错误、Garmin 登录失败或任一天处理失败（失败明细打 stderr）。

## 定时（crontab）

```bash
crontab -e
```

追加一行（每天 09:30，日志在 `data/cron.log`）：

```
30 9 * * * cd /Users/charles/Project/Android/github/garmin-icu-sync && mkdir -p data && .venv/bin/python -m src.main --config config.json --xiaomi-sync >> data/cron.log 2>&1
```

注意 `mkdir -p data` 不能省：shell 重定向在命令执行前打开 `data/cron.log`，目录不存在时整条命令直接失败、同步根本不会启动。

## 开发

pytest 全 mock，不打真实网络：

```bash
.venv/bin/python -m pytest -v
```

设计文档见 `docs/superpowers/specs/`，实现计划见 `docs/superpowers/plans/`。
