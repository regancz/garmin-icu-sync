"""CLI 入口与模块装配。"""

import argparse
import datetime
import sys

from garminconnect import Garmin

from src.config import ConfigError, load_config, update_igp_token, update_strava_cookie
from src.garmin_reader import GarminReader
from src.icu_writer import IcuWriter
from src.igp_sync import run_igp_sync
from src.igp_writer import IgpWriter
from src.mywhoosh_sync import run_mywhoosh_sync
from src.strava_web import StravaWeb
from src.sync import run_sync
from src.weight_sync import run_weight_step


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Garmin → Intervals.icu Wellness 补充同步")
    parser.add_argument("--config", default="config.json", help="配置文件路径")
    parser.add_argument("--days", type=int, default=None, help="回看天数（覆盖配置）")
    parser.add_argument("--dry-run", action="store_true", help="只取数不写入")
    parser.add_argument("--xiaomi-sync", action="store_true", help="先跑小米秤 → Garmin 体重同步")
    parser.add_argument(
        "--igp-sync",
        action="store_true",
        help="补传 Garmin 活动到 iGPSPORT（按 iGPSPORT 已有记录找断档）",
    )
    parser.add_argument("--igp-after", default=None, help="iGPSPORT 补缺回看起点 YYYY-MM-DD（覆盖配置）")
    parser.add_argument("--igp-limit", type=int, default=None, help="iGPSPORT 单次最多补传条数（覆盖配置）")
    parser.add_argument(
        "--mywhoosh-sync",
        action="store_true",
        help="Strava（MyWhoosh）→ Garmin：按设备名挑 MyWhoosh 活动，下载原始 FIT 导入",
    )
    parser.add_argument("--mywhoosh-days", type=int, default=None, help="MyWhoosh 回看天数（覆盖配置）")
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

    igp_after = None
    igp_limit = 20
    if args.igp_sync:
        if "igpsport" not in config:
            print("配置缺少 igpsport 段，无法执行 --igp-sync", file=sys.stderr)
            return 1
        raw_after = args.igp_after or config["igpsport"].get("after")
        if raw_after:
            try:
                igp_after = datetime.date.fromisoformat(raw_after)
            except (TypeError, ValueError):
                print(f"iGPSPORT 回看起点格式错误（应为 YYYY-MM-DD）: {raw_after}", file=sys.stderr)
                return 1
        raw_limit = args.igp_limit if args.igp_limit is not None else config["igpsport"].get("limit", 20)
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 1:
            print("iGPSPORT 单次条数必须是 >= 1 的整数", file=sys.stderr)
            return 1
        igp_limit = raw_limit

    mywhoosh_days = None
    if args.mywhoosh_sync:
        if "strava" not in config:
            print("配置缺少 strava 段，无法执行 --mywhoosh-sync", file=sys.stderr)
            return 1
        mywhoosh_days = (
            args.mywhoosh_days
            if args.mywhoosh_days is not None
            else config.get("mywhoosh", {}).get("days", 7)
        )
        if mywhoosh_days < 1:
            print("--mywhoosh-days 必须 >= 1", file=sys.stderr)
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

    igp_errors = False
    if args.igp_sync:
        section = config["igpsport"]
        try:
            igp_writer = IgpWriter(
                section.get("username", ""),
                section.get("password", ""),
                access_token=section.get("access_token"),
            )
        except Exception as e:
            print(f"iGPSPORT 登录失败: {e}", file=sys.stderr)
            return 1
        if igp_writer.access_token != section.get("access_token"):
            update_igp_token(args.config, igp_writer.access_token)
        ireport = run_igp_sync(
            client, igp_writer, after=igp_after, limit=igp_limit, dry_run=args.dry_run
        )
        print(
            f"igp{marker}: uploaded={len(ireport['uploaded'])} skipped={len(ireport['skipped'])} "
            f"errors={len(ireport['errors'])} gap_days={len(ireport['gap_days'])} "
            f"remaining={ireport['remaining']}"
        )
        if args.dry_run:
            for activity_id in ireport["processed"]:
                print(f"  would upload {activity_id}")
        for err in ireport["errors"]:
            print(f"  {err['activity']}: {err['error']}", file=sys.stderr)
        igp_errors = bool(ireport["errors"])

    mywhoosh_errors = False
    if args.mywhoosh_sync:
        section = config.get("mywhoosh", {})
        try:
            strava = StravaWeb(config["strava"]["cookie"])
        except Exception as e:
            print(f"Strava 会话初始化失败: {e}", file=sys.stderr)
            return 1
        try:
            mreport = run_mywhoosh_sync(
                strava,
                client,
                days=mywhoosh_days,
                limit=section.get("limit", 20),
                dry_run=args.dry_run,
                keywords=section.get("keywords"),
            )
        except Exception as e:
            print(f"MyWhoosh 同步失败: {e}", file=sys.stderr)
            return 1
        finally:
            if strava.cookie != config["strava"]["cookie"]:
                update_strava_cookie(args.config, strava.cookie)
        print(
            f"mywhoosh{marker}: uploaded={len(mreport['uploaded'])} "
            f"skipped={len(mreport['skipped'])} errors={len(mreport['errors'])} "
            f"candidates={len(mreport['candidates'])} remaining={mreport['remaining']}"
        )
        if args.dry_run:
            for activity_id in mreport["processed"]:
                print(f"  would import {activity_id}")
        for err in mreport["errors"]:
            print(f"  {err['activity']}: {err['error']}", file=sys.stderr)
        mywhoosh_errors = bool(mreport["errors"])

    return 1 if (report["errors"] or weight_errors or igp_errors or mywhoosh_errors) else 0


if __name__ == "__main__":
    sys.exit(main())
