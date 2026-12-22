#!/usr/bin/env python3
"""Send group-specific 30-minute push reminders from the confirmed current schedule."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from build_push_payload import _reminders_for_schedule

TZ = ZoneInfo("Europe/Kyiv")
ENDPOINT = "https://svitlo.krrigalerts.pp.ua/api/push/notify"


def main() -> int:
    secret = os.environ.get("PUSH_NOTIFY_SECRET", "").strip()
    if not secret:
        print("PUSH_NOTIFY_SECRET is not configured; app reminders skipped.")
        return 0

    schedule_path = Path("schedule.json")
    if not schedule_path.is_file():
        print("schedule.json is missing; app reminders skipped.")
        return 0

    try:
        schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
        reminders = _reminders_for_schedule(schedule, datetime.now(TZ))
    except Exception as error:
        print(f"Could not build app reminders: {error}", file=sys.stderr)
        return 1

    if not reminders:
        print("No confirmed group transitions are 29–31 minutes away.")
        return 0

    body = json.dumps({"reminders": reminders}, ensure_ascii=False).encode("utf-8")
    request = Request(
        ENDPOINT,
        data=body,
        headers={
            "Authorization": "Bearer " + secret,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "KR-Alerts-Push/1.0 (+https://svitlo.krrigalerts.pp.ua)",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=25) as response:
            result = response.read().decode("utf-8")
            print("App reminder delivery result: " + result)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:300]
        print(f"Push endpoint returned HTTP {error.code}: {detail}", file=sys.stderr)
        return 1
    except URLError as error:
        print(f"Push endpoint request failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
