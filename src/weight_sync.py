"""小米体重 → Garmin 推送与编排。"""

import datetime

from src.config import update_xiaomi_token
from src.xiaomi_client import XiaomiClient
from src.xiaomi_reader import XiaomiReader


def build_weigh_in(record: dict) -> dict:
    """小米记录 → garminconnect.add_body_composition 参数（kg / 百分比）。"""
    ts = record.get("Timestamp") or 0
    iso = datetime.datetime.fromtimestamp(ts).isoformat(timespec="seconds")

    def val(key):
        v = record.get(key)
        return v if v else None

    return {
        "timestamp": iso,
        "weight": record.get("Weight"),
        "percent_fat": val("BodyFat"),
        "percent_hydration": val("BodyWater"),
        "bone_mass": val("BoneMass"),
        "muscle_mass": val("MuscleMass"),
        "basal_met": val("BasalMetabolism"),
        "metabolic_age": val("MetabolicAge"),
        "visceral_fat_rating": val("VisceralFat"),
        "bmi": val("BMI"),
    }


def _existing_timestamps(garmin, start: str, end: str) -> set:
    """Garmin 已有称重的 UTC 秒级时间戳（timestampGMT；date 是本地时间不可直接比）。"""
    existing = set()
    try:
        data = garmin.get_weigh_ins(start, end) or {}
    except Exception:
        return existing
    for summary in data.get("dailyWeightSummaries") or []:
        for metric in summary.get("allWeightMetrics") or []:
            if metric.get("timestampGMT"):
                existing.add(int(metric["timestampGMT"] // 1000))
        latest = summary.get("latestWeight") or {}
        if latest.get("timestampGMT"):
            existing.add(int(latest["timestampGMT"] // 1000))
    return existing


def push_records(garmin, records: list, dry_run: bool = False) -> dict:
    """推送记录到 Garmin；按时间戳去重，单条失败不中断。"""
    report = {"pushed": [], "skipped": [], "errors": []}
    records = [r for r in records if r.get("Weight")]
    if not records:
        return report

    stamps = sorted(int(r.get("Timestamp") or 0) for r in records)
    start = datetime.date.fromtimestamp(stamps[0]).isoformat()
    end = datetime.date.fromtimestamp(stamps[-1]).isoformat()
    existing = _existing_timestamps(garmin, start, end)

    for record in sorted(records, key=lambda r: r.get("Timestamp") or 0):
        label = record.get("Date") or str(record.get("Timestamp"))
        if int(record.get("Timestamp") or 0) in existing:
            report["skipped"].append(label)
            continue
        if dry_run:
            report["pushed"].append(label)
            continue
        try:
            garmin.add_body_composition(**build_weigh_in(record))
            report["pushed"].append(label)
        except Exception as e:
            report["errors"].append({"record": label, "error": str(e)})
    return report


def run_weight_step(config: dict, garmin_client, dry_run: bool = False, config_path: str = None) -> dict:
    """小米取数 → Garmin 推送；token 有刷新时写回 config_path。小米侧异常进 errors，不外抛。"""
    xcfg = config["xiaomi"]
    client = XiaomiClient(username=xcfg.get("username"), password=xcfg.get("password"))
    reader = XiaomiReader(client, model=xcfg.get("model", "yunmai.scales.ms103"))
    try:
        refreshed = reader.login(xcfg.get("token"))
        if refreshed and config_path:
            update_xiaomi_token(config_path, refreshed)
        records = reader.fetch_weights()
    except Exception as e:
        return {"fetched": 0, "pushed": [], "skipped": [], "errors": [{"record": "xiaomi", "error": str(e)}]}
    report = push_records(garmin_client, records, dry_run=dry_run)
    return {"fetched": len(records), **report}
