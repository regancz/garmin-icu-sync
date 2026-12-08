"""回看窗口同步编排：逐日取数 → 构造 payload → merge 写入，单日失败不中断。"""

import datetime

from src.icu_writer import build_payload


def run_sync(reader, writer, days: int, today: datetime.date | None = None, dry_run: bool = False) -> dict:
    today = today or datetime.date.today()
    dates = [(today - datetime.timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
    report = {"processed": dates, "written": [], "skipped": [], "errors": [], "payloads": {}}

    for date in dates:
        try:
            metrics = reader.get_day_metrics(date)
        except Exception as e:
            report["errors"].append({"date": date, "error": str(e)})
            continue

        payload = build_payload(metrics)
        if not payload:
            report["skipped"].append(date)
            continue
        report["payloads"][date] = payload

        if dry_run:
            continue
        try:
            writer.put_day(date, payload)
            report["written"].append(date)
        except Exception as e:
            report["errors"].append({"date": date, "error": str(e)})

    return report
