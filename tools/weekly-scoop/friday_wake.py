#!/usr/bin/env python3
"""Wake the Cursor session every Friday at 7:20am local. No API key."""

import json
import time
from datetime import datetime, timedelta
from pathlib import Path

PROMPT = (Path(__file__).resolve().parent / "friday_prompt.txt").read_text(encoding="utf-8").strip()


def seconds_until_friday() -> int:
    now = datetime.now()
    days = (4 - now.weekday()) % 7
    target = (now + timedelta(days=days)).replace(hour=7, minute=20, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=7)
    return max(1, int((target - now).total_seconds()))


def main() -> None:
    while True:
        secs = seconds_until_friday()
        print(f"next Friday wake in {secs}s", flush=True)
        time.sleep(secs)
        print("AGENT_LOOP_TICK_weekly_scoop " + json.dumps({"prompt": PROMPT}), flush=True)


if __name__ == "__main__":
    main()
