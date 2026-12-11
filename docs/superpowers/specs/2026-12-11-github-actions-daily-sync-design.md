# 定时任务迁移 GitHub Actions — 设计

日期：2026-12-11 ｜ 状态：已批准

## 意图与背景

每日同步目前靠本机 crontab（每天 09:30 跑 `--xiaomi-sync` 全链路，见 README crontab 章节）。定时跑在个人 PC 上依赖机器开机、cron 服务正常，现改为 GitHub Actions 的 schedule 触发，PC 不再承担定时；同步行为保持不变（09:30、7 天回看、幂等）。

## 目标

- 每日 09:30（北京时间）自动跑 `python -m src.main --config config.json --xiaomi-sync`。
- 凭据不落仓库：config.json 全部走 GitHub Secrets。
- 登录态跨 run 复用，避免每天密码登录触发风控。
- 失败可见：run 红灯 + GitHub 失败邮件。
- 支持手动触发补跑（可传 `--days`）与试跑（`--dry-run`）。

## 非目标

- 不改同步逻辑与字段范围（那是 2026-12-08 设计的职责）。
- 不实现小米账号密码登录（`XiaomiClient` 只有 token 登录，密码兜底是另一个 feature）。
- 不做多仓库/多账号。

## 反目标（做出来也算失败）

- 凭据或 token 进 git 历史（包括"加密后提交"）。
- workflow 里出现明文账号：secret 只经环境变量进脚本，不 echo。
- 每天密码登录小米/Garmin（风控风险，这正是要避免的）。

## 约束

- runner 是一次性的：任何写在文件系统上的登录态/run 之间不共享，必须显式持久化。
- `update_xiaomi_token` 会把刷新后的小米 token 写回 config.json（`src/config.py:60`），本地 cron 靠这个续命；迁移后要有人接住这个写回。
- 小米侧**没有密码登录实现**（`XiaomiClient.login_from_token` 是唯一登录路径），token 失效只能人工重取。
- public 仓库 60 天无 commit 活动会被 GitHub 自动停用 scheduled workflow。
- `garminconnect==0.3.22` 原生支持 tokenstore：`login(tokenstore=...)` 优先加载已存 token，失效自动回退账号密码登录，并自动把新 token 写回 tokenstore（`GARMINTOKENS` 环境变量等价生效）。
- 退出码语义已满足无人值守：小米登录失败 → `weight_errors` → 退出码 1（`src/main.py:63,78`），Action 亮红灯。

## 方案取舍

| 方案 | 做法 | 取舍 |
|---|---|---|
| A. 每次全密码登录 | 不持久化任何登录态 | 最简单；每天从 GitHub 机房 IP 密码登录小米/Garmin，风控/登录验证风险最高 |
| **B. cache 复用登录态（选定）** | `actions/cache` 跨 run 保存/恢复小米 token + Garmin tokenstore，失效回退密码登录 | 多约十行 workflow；多数 run 走 token，风控风险接近零 |
| C. 只搬 Garmin→ICU | 小米秤→Garmin 留在 PC cron | 小米侧零风险，但链路重新依赖 PC，与迁移目标矛盾 |

选 B：A 的风控风险是迁移引入的新风险，不可接受；C 与"PC 不再承担定时"的目标冲突。

## 设计

1. **新增 `.github/workflows/daily-sync.yml`**
   - 触发：`schedule: cron '30 1 * * *'`（UTC 01:30 ＝ 北京 09:30）+ `workflow_dispatch`（inputs：`days` 补跑天数、`dry_run` 试跑开关）。
   - `permissions: contents: read`（不需要写仓库）。
   - 步骤：checkout → setup-python（3.13，与本地 venv 一致）→ `pip install -r requirements.txt` → 从 secret `CONFIG_JSON` 还原 `config.json` → 恢复 cache 登录态 → 小米 token 注入 `config.json` → `mkdir -p data` → 跑 `python -m src.main --config config.json --xiaomi-sync`（env `GARMINTOKENS=data/garmin_tokens`）→ 保存 cache 登录态。
2. **凭据**：单个 secret `CONFIG_JSON`＝整份 config.json 内容。跑时 `printf` 进 `config.json`（经环境变量，GitHub 自动脱敏）。
3. **登录态持久化**（cache 路径：`data/garmin_tokens`、`data/xiaomi_token.json`）
   - Garmin：`GARMINTOKENS` 让 garminconnect 自己读写 tokenstore，零代码改动。
   - 小米：run 前把 cache 里的 token 用 `jq` 盖进 `config.json` 的 `xiaomi.token`；run 后把 `config.json` 里（可能已刷新的）`xiaomi.token` 取出存回 cache。代码现有的"写回 config.json"逻辑不动。
   - cache key 每次 run 唯一（`login-state-${{ github.run_id }}`）+ `restore-keys` 前缀取最近一次——cache 条目不可覆盖，固定 key 会导致 token 永远不更新。
4. **README**：crontab 章节替换为 GitHub Actions 章节（secret 设置步骤、手动触发用法、下方两个注意点）；本机 crontab 行移除。

## 已知注意点（写进 README）

- **小米 token 失效无自动兜底**：cache 丢失且 token 过期时，run 红灯、stderr 明细提示 xiaomi 登录失败；自救＝重取 token 更新 `CONFIG_JSON` secret。Garmin 无此问题（密码兜底内建于 garminconnect）。
- **60 天无提交自动停用 scheduled workflow**（public 仓库）：不加心跳提交（保持仓库干净）。收到 GitHub 停用邮件→Actions 页重新启用→`workflow_dispatch` 传大 `--days` 补跑即可（Garmin 侧数据都在，补得回来）。
- GitHub schedule 触发有 10～30 分钟抖动，对按天幂等同步无影响。

## 留给实现的细节

- YAML 具体写法、cache save/restore 步骤组织、`jq` 注入命令。
- `workflow_dispatch` 的 `days`/`dry_run` 如何拼进命令行（空值即省略 flag）。
- `gh secret set CONFIG_JSON` 的执行时机（用主 checkout 里现成的 config.json）。
