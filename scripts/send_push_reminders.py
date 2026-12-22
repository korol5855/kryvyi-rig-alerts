#!/usr/bin/env python3
"""Send group-specific 30-minute push reminders from the confirmed current schedule."""
from __future__ import annotations

import hashlib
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

    if reminders:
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
    else:
        print("No confirmed group transitions are 29–31 minutes away.")

    # Daily greetings are sent once per Kyiv calendar day, 10 minutes before each event.
    if now.strftime("%H:%M") in {"04:50", "21:50"}:
        greeting_state_path = Path(".runtime-state/daily-greeting-state.json")
        try:
            greeting_state = json.loads(greeting_state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            greeting_state = {"sent": []}
        sent_greetings = set(greeting_state.get("sent", []))
        greeting_key = now.strftime("%Y-%m-%d") + ":" + now.strftime("%H:%M")
        if greeting_key not in sent_greetings:
            if now.strftime("%H:%M") == "04:50":
                title = "🌞 Доброго ранку!"
                greeting = "👋 Гарного дня! ☀️"
                kind = "morning_greeting"
            else:
                title = "🌙 На добраніч!"
                greeting = "✨ Солодких снів! 😴"
                kind = "night_greeting"
            change = {
                "kind": "daily_greeting",
                "hash": hashlib.sha256(greeting_key.encode("utf-8")).hexdigest(),
                "date": now.date().isoformat(),
                "groups": [f"{number}.1" for number in range(1, 19)],
                "title": title,
                "body": greeting,
                "url": "https://svitlo.krrigalerts.pp.ua/",
            }
            greeting_body = json.dumps({"changes": [change]}, ensure_ascii=False).encode("utf-8")
            greeting_request = Request(
                ENDPOINT,
                data=greeting_body,
                headers={
                    "Authorization": "Bearer " + secret,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "KR-Alerts-Push/1.0 (+https://svitlo.krrigalerts.pp.ua)",
                },
                method="POST",
            )
            try:
                with urlopen(greeting_request, timeout=25) as response:
                    result = response.read().decode("utf-8")
                    print("Daily greeting delivery result: " + result)
                sent_greetings.add(greeting_key)
                greeting_state_path.parent.mkdir(parents=True, exist_ok=True)
                greeting_state_path.write_text(
                    json.dumps({"sent": sorted(sent_greetings)[-60:]}, ensure_ascii=False, indent=2) + "\\n",
                    encoding="utf-8",
                )
            except HTTPError as error:
                detail = error.read().decode("utf-8", errors="replace")[:300]
                print(f"Greeting endpoint returned HTTP {error.code}: {detail}", file=sys.stderr)
                return 1
            except URLError as error:
                print(f"Greeting endpoint request failed: {error}", file=sys.stderr)
                return 1
        else:
            print("Daily greeting already sent for this event.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
