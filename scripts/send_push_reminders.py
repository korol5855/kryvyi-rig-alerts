#!/usr/bin/env python3
"""Send schedule reminders and daily greetings through the KR Alerts push endpoint."""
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
from detect_schedule_changes import GROUPS, PUBLISHED, day_is_fully_published, day_states

TZ = ZoneInfo("Europe/Kyiv")
ENDPOINT = "https://svitlo.krrigalerts.pp.ua/api/push/notify"
GREETING_CATCH_UP_MINUTES = 15

def _no_outages_notifications(schedule: dict, now: datetime) -> list[dict]:
    """Notify a group once its confirmed current-day schedule has no remaining outages."""
    if not day_is_fully_published(schedule, "today"):
        return []

    minute_now = now.hour * 60 + now.minute
    notifications = []
    for group in GROUPS:
        entry = (schedule.get(group) or {}).get("today")
        if not isinstance(entry, dict) or entry.get("status") not in PUBLISHED:
            continue
        if entry.get("status") == "NoOutages":
            no_future_outages = True
        else:
            slots = entry.get("slots")
            if not isinstance(slots, list) or not slots:
                continue
            current_slot = next((slot for slot in slots
                if isinstance(slot, dict)
                and isinstance(slot.get("start"), int)
                and isinstance(slot.get("end"), int)
                and slot["start"] <= minute_now < slot["end"]), None)
            if not current_slot or current_slot.get("type") != "NotPlanned":
                continue
            no_future_outages = not any(
                isinstance(slot, dict) and slot.get("type") == "Definite"
                and isinstance(slot.get("end"), int) and slot["end"] > minute_now
                for slot in slots
            )
        if not no_future_outages:
            continue
        identity = {
            "date": str(entry.get("date", ""))[:10],
            "status": entry.get("status"),
            "states": day_states(entry),
        }
        digest = hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        notifications.append({
            "kind": "no_outages_today",
            "date": identity["date"],
            "groups": [group],
            "hash": digest,
        })
    return notifications



def _delivery_succeeded(response_text: str) -> bool:
    """Only treat an API response as successful when no targets failed."""
    try:
        result = json.loads(response_text)
    except (TypeError, json.JSONDecodeError):
        return False
    return isinstance(result, dict) and type(result.get("failed")) is int and result["failed"] == 0


def _greeting_event_for_time(now: datetime) -> str | None:
    """Return a greeting event during its 15-minute catch-up window."""
    minute_of_day = now.hour * 60 + now.minute
    for event, target_minute in (("morning", 6 * 60), ("night", 22 * 60)):
        elapsed = minute_of_day - target_minute
        if 0 <= elapsed <= GREETING_CATCH_UP_MINUTES:
            return event
    return None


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
        now = datetime.now(TZ)
        schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
        reminders = _reminders_for_schedule(schedule, now) + _no_outages_notifications(schedule, now)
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
                if not _delivery_succeeded(result):
                    print("App reminder delivery reported failures; workflow will retry.", file=sys.stderr)
                    return 1
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:300]
            print(f"Push endpoint returned HTTP {error.code}: {detail}", file=sys.stderr)
            return 1
        except URLError as error:
            print(f"Push endpoint request failed: {error}", file=sys.stderr)
            return 1
    else:
        print("No confirmed group transitions or no-outages notices are due.")

    # Catch up briefly if GitHub Actions starts late; persisted state prevents duplicates.
    greeting_event = _greeting_event_for_time(now)

    if greeting_event:
        greeting_state_path = Path(".runtime-state/daily-greeting-state.json")
        try:
            greeting_state = json.loads(greeting_state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            greeting_state = {"sent": []}
        sent_greetings = set(greeting_state.get("sent", []))
        greeting_key = now.strftime("%Y-%m-%d") + ":" + greeting_event
        if greeting_key not in sent_greetings:
            if greeting_event == "morning":
                title = "Добрий ранок 👋"
                greeting = ""
            else:
                title = "Тихої ночі 🌙"
                greeting = ""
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
                    if not _delivery_succeeded(result):
                        print("Daily greeting delivery reported failures; it will be retried.", file=sys.stderr)
                        return 1
                sent_greetings.add(greeting_key)
                greeting_state_path.parent.mkdir(parents=True, exist_ok=True)
                greeting_state_path.write_text(
                    json.dumps({"sent": sorted(sent_greetings)[-60:]}, ensure_ascii=False, indent=2) + "\n",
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
