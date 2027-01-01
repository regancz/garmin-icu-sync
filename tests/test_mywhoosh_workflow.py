"""mywhoosh-sync workflow 的结构不变量。"""

from pathlib import Path

import yaml

WORKFLOW = Path(".github/workflows/mywhoosh-sync.yml")


def test_workflow_invariants():
    wf = yaml.safe_load(WORKFLOW.read_text())
    on = wf[True]  # PyYAML 把裸 on 解析成布尔 True
    assert on["schedule"] == [{"cron": "20 2 * * *"}]
    assert set(on["workflow_dispatch"]["inputs"]) == {"days", "dry_run"}
    assert wf["permissions"] == {"contents": "read"}
    assert wf["concurrency"] == {"group": "mywhoosh-sync", "cancel-in-progress": False}
    job = wf["jobs"]["sync"]
    assert job["timeout-minutes"] == 15
    steps = job["steps"]
    runs = [s.get("run", "") for s in steps]
    sync_run = next(r for r in runs if "src.main" in r)
    assert "mkdir -p data" in sync_run
    assert "--mywhoosh-sync" in sync_run
    assert "--mywhoosh-days" in sync_run and "--dry-run" in sync_run
    sync_step = next(s for s in steps if s.get("run", "") == sync_run)
    assert sync_step["env"]["GARMINTOKENS"] == "data/garmin_tokens"


def test_no_secrets_or_inputs_inline_and_state_persistence():
    text = WORKFLOW.read_text()
    wf = yaml.safe_load(text)
    steps = wf["jobs"]["sync"]["steps"]
    for step in steps:
        # secret 与 dispatch 输入都只能经 env 进 run 块，内联会被注入 shell
        assert "secrets." not in step.get("run", "")
        assert "${{ inputs." not in step.get("run", "")
    assert "${{ secrets.CONFIG_JSON }}" in text
    sync_step = next(s for s in steps if "src.main" in s.get("run", ""))
    assert sync_step["env"]["INPUT_DAYS"] == "${{ inputs.days }}"
    assert sync_step["env"]["INPUT_DRY_RUN"] == "${{ inputs.dry_run }}"
    all_runs = " ".join(s.get("run", "") for s in steps)
    assert ".strava.cookie" in all_runs  # jq 注入 + 回存
    for path in ("data/garmin_tokens", "data/strava_cookie.txt", "data/mywhoosh_state.json"):
        assert text.count(path) >= 2
    assert "${{ github.run_id }}" in text and "restore-keys" in text
