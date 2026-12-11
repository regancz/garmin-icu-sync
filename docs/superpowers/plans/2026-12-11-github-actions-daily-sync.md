# GitHub Actions 定时同步 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 每日同步从本机 crontab 迁移到 GitHub Actions 定时跑，登录态跨 run 复用，行为与现状一致。

**Architecture:** 单 workflow 文件（schedule + workflow_dispatch）跑现有 CLI；凭据来自 secret `CONFIG_JSON` 在 runner 上还原成 config.json；Garmin 登录态靠 `GARMINTOKENS` tokenstore（garminconnect 内建），小米 token 由 workflow 用 jq 在 config.json 与 actions/cache 之间往返。Python 代码零改动。

**Tech Stack:** GitHub Actions（ubuntu-latest、actions/setup-python、actions/cache）、Python 3.13、PyYAML（仅测试用）、jq（runner 自带）。

**Spec:** `docs/superpowers/specs/2026-12-11-github-actions-daily-sync-design.md`

## Global Constraints

- 凭据/token 永不进 git 历史；secret 只经 `env:` 传入步骤，`run:` 块里不得出现 `${{ secrets.* }}`。
- 定时表达式固定 `'30 1 * * *'`（UTC 01:30 ＝ 北京 09:30）。
- `permissions: contents: read`，不给写权限。
- 同步命令固定 `python -m src.main --config config.json --xiaomi-sync`，env `GARMINTOKENS: data/garmin_tokens`。
- cache 持久化路径固定 `data/garmin_tokens` 与 `data/xiaomi_token.json`；cache key 必须含 `${{ github.run_id }}`（条目不可覆盖）且带 `restore-keys` 前缀取最近一次。
- 小米 token 往返固定：注入 `jq --slurpfile t data/xiaomi_token.json '.xiaomi.token = $t[0]'`，回存 `jq '.xiaomi.token' config.json > data/xiaomi_token.json`。
- 运行前必须 `mkdir -p data`（tokenstore 写失败是静默的，会导致退回每天密码登录）。
- 不改任何 Python 源码与现有测试；退出码语义保持现状（小米失败 → 退出码 1 → run 红灯）。

## Review Focus

1. **cache key 固定** → token 永远不更新，数天后小米段必然失效。Task 1 测试断言 key 含 `run_id` 且有 `restore-keys`。
2. **登录态没存上**（漏 `GARMINTOKENS` 或漏 `mkdir -p data`）→ 静默退回每天密码登录，风控风险悄悄回来。Task 1 测试断言两者都在。
3. **小米 token jq 往返写错** → 数天后（secret 里的旧 token 过期）xiaomi 段每天红灯。Task 1 测试断言注入/回存命令与 cache 路径。
4. **cron 时区写错**（如 `30 9` ＝ 北京 17:30）→ 跑在错误时间。Task 1 测试断言恰为 `30 1 * * *`。
5. **secret 泄漏**（把 `${{ secrets.CONFIG_JSON }}` 内联进 run 再 echo）→ 日志脱敏之外的泄漏面。Task 1 测试断言 secret 只经 env。

---

### Task 1: daily-sync workflow（TDD 钉住全部不变量）

**Files:**
- Create: `.github/workflows/daily-sync.yml`
- Create: `tests/test_workflow.py`
- Modify: `requirements.txt`（加 pyyaml，精确版本钉死，风格同 requests==2.34.2）

**Interfaces:**
- Consumes: 无（不改 src/）。
- Produces: workflow 文件名 `daily-sync.yml`（Task 3 的 `gh workflow run` 按此名引用）；dispatch inputs 名 `days`（字符串，默认 `''`）与 `dry_run`（boolean，默认 `false`）。

- [ ] **Step 1: 环境准备**

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pyyaml
.venv/bin/pip freeze | grep -i pyyaml   # 记下版本号，如 6.0.3
```

把 `pyyaml==<上一步版本号>` 追加进 `requirements.txt`（精确 pin）。然后确认基线绿：`.venv/bin/python -m pytest -q` 全 PASS。

- [ ] **Step 2: 写失败测试 `tests/test_workflow.py`**

用 `yaml.safe_load` 读 `.github/workflows/daily-sync.yml`（repo 根为 cwd 基准，`testpaths=tests`、`pythonpath=.` 已配好）。两个测试函数：

```python
def test_workflow_invariants():
    wf = yaml.safe_load(Path(".github/workflows/daily-sync.yml").read_text())
    on = wf[True]  # PyYAML 把裸 on 解析成布尔 True
    assert on["schedule"] == [{"cron": "30 1 * * *"}]
    assert set(on["workflow_dispatch"]["inputs"]) == {"days", "dry_run"}
    assert wf["permissions"] == {"contents": "read"}
    steps = wf["jobs"]["sync"]["steps"]
    runs = [s.get("run", "") for s in steps]
    sync_run = next(r for r in runs if "src.main" in r)
    assert "mkdir -p data" in sync_run
    assert "--xiaomi-sync" in sync_run
    assert "--days" in sync_run and "--dry-run" in sync_run
    sync_step = next(s for s in steps if s.get("run", "") is sync_run)
    assert sync_step["env"]["GARMINTOKENS"] == "data/garmin_tokens"


def test_no_secrets_inline_and_state_persistence():
    text = Path(".github/workflows/daily-sync.yml").read_text()
    wf = yaml.safe_load(text)
    # Review Focus 5：secret 只经 env 传递，run 块不得内联
    for step in wf["jobs"]["sync"]["steps"]:
        assert "secrets." not in step.get("run", "")
    assert "${{ secrets.CONFIG_JSON }}" in text
    # Review Focus 2/3：登录态持久化三件套
    all_runs = " ".join(s.get("run", "") for s in wf["jobs"]["sync"]["steps"])
    assert ".xiaomi.token" in all_runs           # jq 注入 + 回存
    # save 与 restore 都要声明这两个路径（各至少出现 2 次）
    assert text.count("data/garmin_tokens") >= 2 and text.count("data/xiaomi_token.json") >= 2
    # Review Focus 1：key 唯一 + 前缀恢复
    assert "${{ github.run_id }}" in text and "restore-keys" in text
```

（`sync_run` 与 `sync_step` 是同一字符串对象即可，如 `is` 不稳就改用 `==` 再定位。）

- [ ] **Step 3: 跑测试确认失败**

Run: `.venv/bin/python -m pytest tests/test_workflow.py -v`
Expected: FAIL（workflow 文件不存在 → `FileNotFoundError`）

- [ ] **Step 4: 写 `.github/workflows/daily-sync.yml`**

骨架与全部钉死值（步骤顺序固定）：

- `name: daily-sync`；`on.schedule: - cron: "30 1 * * *"`；`on.workflow_dispatch.inputs`：`days: {description: 回看天数（留空默认 7）, default: ""}`、`dry_run: {description: 试跑不写入, type: boolean, default: false}`。
- `permissions: contents: read`；`jobs.sync` on `ubuntu-latest`。
- steps 顺序：
  1. checkout（`actions/checkout@v4`）。
  2. setup-python（`actions/setup-python@v5`，`python-version: "3.13"`）+ `pip install -r requirements.txt`。
  3. 还原 config：`env: CONFIG_JSON: ${{ secrets.CONFIG_JSON }}`，run：`printf '%s' "$CONFIG_JSON" > config.json`。
  4. `actions/cache/restore@v4`：`path: | data/garmin_tokens / data/xiaomi_token.json`，`key: login-state-${{ github.run_id }}`，`restore-keys: | login-state-`。
  5. 小米 token 注入（文件存在才注入）：run 内容固定为
     ```bash
     mkdir -p data
     if [ -s data/xiaomi_token.json ]; then
       jq --slurpfile t data/xiaomi_token.json '.xiaomi.token = $t[0]' config.json > config.tmp && mv config.tmp config.json
     fi
     ```
  6. 同步：`env: GARMINTOKENS: data/garmin_tokens`，run 内容固定为
     ```bash
     ARGS=(--config config.json --xiaomi-sync)
     [ -n "${{ inputs.days }}" ] && ARGS+=(--days "${{ inputs.days }}")
     [ "${{ inputs.dry_run }}" = "true" ] && ARGS+=(--dry-run)
     python -m src.main "${ARGS[@]}"
     ```
  7. 小米 token 回存：run `jq '.xiaomi.token' config.json > data/xiaomi_token.json`。
  8. `actions/cache/save@v4`：`path` 同 4，`key: login-state-${{ github.run_id }}`（跑完保存，含失败路径用 `if: always()` 放在 save 之前保底——save 步骤本身 `if: always()`）。

- [ ] **Step 5: 跑测试确认通过**

Run: `.venv/bin/python -m pytest tests/test_workflow.py -v && .venv/bin/python -m pytest -q`
Expected: 全 PASS（含既有测试零回归）

- [ ] **Step 6: Commit**

```bash
git add .github/workflows/daily-sync.yml tests/test_workflow.py requirements.txt
git commit -m "feat: daily-sync GitHub Actions workflow（登录态 cache 复用）"
```

---

### Task 2: README 换 GitHub Actions 章节

**Files:**
- Modify: `README.md`（替换「## 定时（crontab）」整章；「安装」「配置」「用法」不动）

**Interfaces:**
- Consumes: Task 1 的 secret 名 `CONFIG_JSON`、workflow 名 `daily-sync.yml`、dispatch inputs 名。
- Produces: 无。

- [ ] **Step 1: 重写定时章节**

「## 定时（crontab）」到「## 开发」之前的全部内容替换为「## 定时（GitHub Actions）」，内容覆盖（prose 自由，事实钉死）：

- 触发：每日 09:30 北京时间（cron `30 1 * * *` UTC）自动跑全链路 `--xiaomi-sync`；GitHub schedule 有 10～30 分钟抖动，不影响按天幂等。
- 配置一次性：repo Settings → Secrets → Actions 新建 `CONFIG_JSON`，值为整份 config.json 内容（可 `gh secret set CONFIG_JSON < config.json`）。
- 手动触发：Actions 页 `daily-sync` → Run workflow，`days` 补跑天数（如 30）、勾 `dry_run` 试跑。
- 注意点一：小米 token 失效无自动兜底（只实现了 token 登录）——run 红灯且 stderr 有 xiaomi 登录失败时，重取 token 更新 `CONFIG_JSON` secret。
- 注意点二：public 仓库 60 天无 commit 会被 GitHub 停用 scheduled workflow——收到邮件后 Actions 页重新启用，再手动 dispatch 传大 `days` 补跑即可。
- 本机 crontab 那行已弃用，应删除。

- [ ] **Step 2: 校验**

Run: `grep -n "crontab" README.md`
Expected: 仅剩「本机 crontab 那行已弃用」这类提及，不再有可照抄的 crontab 命令行；再通读一遍章节确认四个钉死事实（secret 名、cron 对应时间、两个注意点）都在。

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: 定时章节改为 GitHub Actions 部署"
```

---

### Task 3: 上线（含真实验证跑）

**Files:**
- 无新文件；动的是 GitHub 仓库设置、本机 crontab。

**Interfaces:**
- Consumes: Task 1/2 合入 main 后的 `daily-sync.yml`；主 checkout `/Users/charles/Project/Android/github/garmin-icu-sync/config.json`（现用配置，含最新小米 token）。
- Produces: 仓库 secret `CONFIG_JSON`；一次绿的 dry-run 与真实 run。

- [ ] **Step 1: 开 PR 合入 main**

用 pull-request-authoring 技能把 `decent-termite` 开 PR 合入 `main` 并 push。Check: `gh pr view --json state` 为 MERGED，origin/main 上有 `.github/workflows/daily-sync.yml`（schedule 只在默认分支生效，必须先合入再验证）。

- [ ] **Step 2: 写入 secret（外发动作，执行前和用户确认一次）**

```bash
gh secret set CONFIG_JSON --repo regancz/garmin-icu-sync < /Users/charles/Project/Android/github/garmin-icu-sync/config.json
```

（不回显内容。）Check: `gh secret list --repo regancz/garmin-icu-sync` 含 `CONFIG_JSON`。

- [ ] **Step 3: dry-run 验证**

Run: `gh workflow run daily-sync.yml --repo regancz/garmin-icu-sync -f dry_run=true -f days=7`
Check: run 绿；日志出现 `weight ...` 与 `sync (dry-run): ... would write <date>: ...` 行，无 `Garmin 登录失败`。

- [ ] **Step 4: 真实验证跑**

Run: `gh workflow run daily-sync.yml --repo regancz/garmin-icu-sync`
Check: run 绿；`gh run list --workflow=daily-sync.yml -L 1` 状态 success；日志 `sync: written=...`（ICU 侧用户可抽查当天 Wellness）。

- [ ] **Step 5: 移除本机 crontab（外发动作，执行前和用户确认一次；用户可选自己删）**

`crontab -l` 找到含 `garmin-icu-sync` 的行，过滤后重装 crontab。Check: `crontab -l` 不再含 `garmin-icu-sync`。
