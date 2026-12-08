"""CLI 入口与模块装配。"""

import argparse
import sys

from garminconnect import Garmin

from src.config import ConfigError, load_config
from src.garmin_reader import GarminReader
from src.icu_writer import IcuWriter
from src.sync import run_sync
from src.weight_sync import run_weight_step


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Garmin → Intervals.icu Wellness 补充同步")
    parser.add_argument("--config", default="config.json", help="配置文件路径")
    parser.add_argument("--days", type=int, default=None, help="回看天数（覆盖配置）")
    parser.add_argument("--dry-run", action="store_true", help="只取数不写入")
    parser.add_argument("--xiaomi-sync", action="store_true", help="先跑小米秤 → Garmin 体重同步")
    args = parser.parse_args(argv)

    if args.days is not None and args.days < 1:
        print("--days 必须 >= 1", file=sys.stderr)
        return 1

    try:
        config = load_config(args.config)
    except ConfigError as e:
        print(f"配置错误: {e}", file=sys.stderr)
        return 1

    if args.xiaomi_sync and "xiaomi" not in config:
        print("配置缺少 xiaomi 段，无法执行 --xiaomi-sync", file=sys.stderr)
        return 1

    days = args.days if args.days is not None else config["sync"]["days"]

    try:
        client = Garmin(
            config["garmin"]["email"],
            config["garmin"]["password"],
            is_cn=config["garmin"]["domain"] == "CN",
        )
        client.login()
    except Exception as e:
        print(f"Garmin 登录失败: {e}", file=sys.stderr)
        return 1

    reader = GarminReader(client)
    writer = IcuWriter(config["intervals_icu"]["user_id"], config["intervals_icu"]["api_key"])

    weight_errors = False
    if args.xiaomi_sync:
        wreport = run_weight_step(config, client, dry_run=args.dry_run, config_path=args.config)
        marker = " (dry-run)" if args.dry_run else ""
        print(
            f"weight{marker}: fetched={wreport['fetched']} pushed={len(wreport['pushed'])} "
            f"skipped={len(wreport['skipped'])} errors={len(wreport['errors'])}"
        )
        for err in wreport["errors"]:
            print(f"  {err['record']}: {err['error']}", file=sys.stderr)
        weight_errors = bool(wreport["errors"])

    report = run_sync(reader, writer, days, dry_run=args.dry_run)

    marker = " (dry-run)" if args.dry_run else ""
    print(
        f"sync{marker}: written={len(report['written'])} "
        f"skipped={len(report['skipped'])} errors={len(report['errors'])}"
    )
    if args.dry_run:
        for date, payload in report["payloads"].items():
            print(f"  would write {date}: {payload}")
    for err in report["errors"]:
        print(f"  {err['date']}: {err['error']}", file=sys.stderr)

    return 1 if (report["errors"] or weight_errors) else 0


if __name__ == "__main__":
    sys.exit(main())
