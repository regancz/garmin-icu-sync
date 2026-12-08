#!/usr/bin/env python3
"""一次性探测：抓取 Garmin 原始返回存为 tests/fixtures（只读，不写任何远端）。"""
import inspect
import json
import sys

sys.path.insert(0, ".")
from garminconnect import Garmin  # noqa: E402

from src.config import load_config  # noqa: E402

DATE = sys.argv[1] if len(sys.argv) > 1 else "2026-12-07"


def main():
    cfg = load_config("config.json")
    client = Garmin(
        cfg["garmin"]["email"],
        cfg["garmin"]["password"],
        is_cn=cfg["garmin"]["domain"] == "CN",
    )
    client.login()
    print(f"logged in, probing date={DATE}")

    def capture(name, candidates):
        for label, call in candidates:
            try:
                raw = call()
            except Exception as e:
                print(f"  {name}: {label} -> FAIL {type(e).__name__}: {e}")
                continue
            with open(f"tests/fixtures/garmin_{name}.json", "w") as f:
                json.dump(raw, f, indent=2, ensure_ascii=False, default=str)
            size = len(json.dumps(raw, default=str)) if raw is not None else 0
            print(f"  {name}: {label} -> OK ({type(raw).__name__}, {size} bytes)")
            return raw
        with open(f"tests/fixtures/garmin_{name}.json", "w") as f:
            json.dump(None, f)
        print(f"  {name}: NOT AVAILABLE")
        return None

    capture("respiration", [
        ("get_respiration_data(date)", lambda: client.get_respiration_data(DATE)),
    ])
    capture("readiness", [
        ("get_training_readiness(date)", lambda: client.get_training_readiness(DATE)),
        ("get_training_readiness(date,date)", lambda: client.get_training_readiness(DATE, DATE)),
        ("get_morning_training_readiness(date)", lambda: client.get_morning_training_readiness(DATE)),
    ])
    capture("sleep", [
        ("get_sleep_data(date)", lambda: client.get_sleep_data(DATE)),
        ("get_sleep_daily(date)", lambda: client.get_sleep_daily(DATE)),
    ])


if __name__ == "__main__":
    print("signatures:")
    from garminconnect import Garmin as G
    for m in ("get_respiration_data", "get_training_readiness", "get_morning_training_readiness", "get_sleep_data", "get_sleep_daily"):
        try:
            print(f"  {m}{inspect.signature(getattr(G, m))}")
        except Exception as e:
            print(f"  {m}: {e}")
    main()
