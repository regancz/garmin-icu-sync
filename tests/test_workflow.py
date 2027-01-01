"""daily-sync workflow 的结构不变量（钉住 Review Focus 的坑）。"""

from pathlib import Path

import yaml

WORKFLOW = Path(".github/workflows/daily-sync.yml")


def test_workflow_invariants():
    wf = yaml.safe_load(WORKFLOW.read_text())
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
    sync_step = next(s for s in steps if s.get("run", "") == sync_run)
    assert sync_step["env"]["GARMINTOKENS"] == "data/garmin_tokens"


def test_no_secrets_inline_and_state_persistence():
    text = WORKFLOW.read_text()
    wf = yaml.safe_load(text)
    # Review Focus 5：secret 只经 env 传递，run 块不得内联
    for step in wf["jobs"]["sync"]["steps"]:
        assert "secrets." not in step.get("run", "")
        # dispatch 输入同理：内联进 run 块会被注入 shell
        assert "${{ inputs." not in step.get("run", "")
    assert "${{ secrets.CONFIG_JSON }}" in text
    # Review Focus 2/3：登录态持久化三件套
    all_runs = " ".join(s.get("run", "") for s in wf["jobs"]["sync"]["steps"])
    assert ".xiaomi.token" in all_runs           # jq 注入 + 回存
    # save 与 restore 都要声明这两个路径（各至少出现 2 次）
    assert text.count("data/garmin_tokens") >= 2 and text.count("data/xiaomi_token.json") >= 2
    # Review Focus 1：key 唯一 + 前缀恢复
    assert "${{ github.run_id }}" in text and "restore-keys" in text
