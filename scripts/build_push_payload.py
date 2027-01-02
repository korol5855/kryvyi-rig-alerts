#!/usr/bin/env python3
"""Build group-targeted push notifications from schedule changes and upcoming transitions."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from detect_schedule_changes import (
    GROUPS, PUBLISHED, day_changed, day_is_fully_published, day_states,
    publication_date, semantic_hash,
)

TZ = ZoneInfo("Europe/Kyiv")
REMINDER_WINDOW_MINUTES = 2
REMINDER_LEAD_MINUTES = 30


def _is_published(entry: object) -> bool:
    return isinstance(entry, dict) and entry.get("status") in PUBLISHED


def _clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _reminders_for_schedule(schedule: dict, now: datetime) -> list[dict]:
    """Return upcoming confirmed transitions in the 29–31 minute delivery window."""
    grouped: dict[tuple[str, str, int], list[str]] = {}
    complete_days = {day_key for day_key in ("today", "tomorrow") if day_is_fully_published(schedule, day_key)}
    for group in GROUPS:
        group_data = schedule.get(group)
        if not isinstance(group_data, dict):
            continue
        for day_key in complete_days:
            entry = group_data.get(day_key)
            if not _is_published(entry) or not isinstance(entry.get("slots"), list):
                continue
            date_text = str(entry.get("date", ""))[:10]
            try:
                event_date = datetime.fromisoformat(date_text).date()
            except ValueError:
                continue
            if event_date not in {now.date(), (now + timedelta(days=1)).date()}:
                continue
            previous_state = None
            for slot in entry["slots"]:
                if not isinstance(slot, dict):
                    continue
                try:
                    start, end = int(slot["start"]), int(slot["end"])
                except (KeyError, TypeError, ValueError):
                    continue
                state = {"Definite": "off", "NotPlanned": "on"}.get(slot.get("type"))
                if state is None or start < 0 or end > 1440 or start >= end:
                    previous_state = None
                    continue
                if previous_state is not None and state != previous_state and start > 0:
                    event_at = datetime.combine(event_date, datetime.min.time(), TZ) + timedelta(minutes=start)
                    minutes_until = (event_at - now).total_seconds() / 60
                    if REMINDER_LEAD_MINUTES - REMINDER_WINDOW_MINUTES / 2 <= minutes_until <= REMINDER_LEAD_MINUTES + REMINDER_WINDOW_MINUTES / 2:
                        kind = "reminder_outage" if state == "off" else "reminder_power"
                        key = (kind, event_date.isoformat(), start)
                        grouped.setdefault(key, []).append(group)
                previous_state = state

        # Also handle a genuine state change exactly at midnight.
        if {"today", "tomorrow"}.issubset(complete_days):
            today_slots = (group_data.get("today") or {}).get("slots") or []
            tomorrow_slots = (group_data.get("tomorrow") or {}).get("slots") or []
            if today_slots and tomorrow_slots:
                before = {"Definite": "off", "NotPlanned": "on"}.get(today_slots[-1].get("type"))
                after = {"Definite": "off", "NotPlanned": "on"}.get(tomorrow_slots[0].get("type"))
                event_date = (now + timedelta(days=1)).date()
                event_at = datetime.combine(event_date, datetime.min.time(), TZ)
                minutes_until = (event_at - now).total_seconds() / 60
                if before is not None and after is not None and before != after and REMINDER_LEAD_MINUTES - REMINDER_WINDOW_MINUTES / 2 <= minutes_until <= REMINDER_LEAD_MINUTES + REMINDER_WINDOW_MINUTES / 2:
                    kind = "reminder_outage" if after == "off" else "reminder_power"
                    key = (kind, event_date.isoformat(), 0)
                    grouped.setdefault(key, []).append(group)

    reminders = []
    for (kind, date_text, minute), groups in grouped.items():
        identity = f"{kind}|{date_text}|{minute}"
        reminders.append({
            "kind": kind, "date": date_text, "time": _clock(minute), "minute": minute,
            "groups": groups, "hash": hashlib.sha256(identity.encode("utf-8")).hexdigest(),
        })
    return reminders


def build_payload(old_schedule: dict, new_schedule: dict, now: datetime | None = None) -> dict:
    now = (now or datetime.now(TZ)).astimezone(TZ)
    changes = []
    old_emergency = old_schedule.get("emergencyStatus") if isinstance(old_schedule, dict) else None
    new_emergency = new_schedule.get("emergencyStatus") if isinstance(new_schedule, dict) else None
    old_active = isinstance(old_emergency, dict) and old_emergency.get("active") is True
    new_active = isinstance(new_emergency, dict) and new_emergency.get("active") is True
    if new_active or old_active != new_active:
        emergency_date = (
            str(new_emergency.get("date", ""))[:10] if new_active
            else str(old_emergency.get("date", ""))[:10]
        )
        emergency_stamp = (
            new_emergency.get("updatedOn") if new_active
            else (new_emergency.get("cancelledOn") if isinstance(new_emergency, dict) else None)
        )
        identity = f"emergency|{'started' if new_active else 'cancelled'}|{emergency_date}|{emergency_stamp or ''}"
        changes.append({
            "kind": "emergency_started" if new_active else "emergency_cancelled",
            "date": emergency_date,
            "groups": list(GROUPS),
            "hash": hashlib.sha256(identity.encode("utf-8")).hexdigest(),
        })
    for day_key in ("today", "tomorrow"):
        if not day_is_fully_published(new_schedule, day_key):
            continue
        changed_groups = {"schedule_changed": [], "tomorrow_schedule": []}
        for group in GROUPS:
            old_group = old_schedule.get(group) or {}
            new_entry = (new_schedule.get(group) or {}).get(day_key)
            old_entry = old_group.get(day_key)
            rollover_entry = old_group.get("tomorrow") if day_key == "today" else None
            same_rollover = (
                isinstance(rollover_entry, dict) and isinstance(new_entry, dict)
                and str(rollover_entry.get("date", ""))[:10] == str(new_entry.get("date", ""))[:10]
                and day_states(rollover_entry) == day_states(new_entry)
            )
            if same_rollover:
                continue
            if day_key == "tomorrow" and not _is_published(old_entry):
                changed_groups["tomorrow_schedule"].append(group)
            elif day_changed(old_entry, new_entry):
                changed_groups["schedule_changed"].append(group)
        for kind, groups in changed_groups.items():
            if groups:
                changes.append({
                    "kind": kind, "day": day_key,
                    "date": publication_date(new_schedule, day_key),
                    "groups": groups, "hash": semantic_hash(new_schedule, day_key),
                })
    return {"changes": changes, "reminders": _reminders_for_schedule(new_schedule, now)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--old", default="old-schedule.json")
    parser.add_argument("--new", default="schedule.json")
    parser.add_argument("--output", default="push-payload.json")
    parser.add_argument("--now", help="Test-only current time in ISO 8601 format")
    args = parser.parse_args()
    old_schedule = json.loads(Path(args.old).read_text(encoding="utf-8"))
    new_schedule = json.loads(Path(args.new).read_text(encoding="utf-8"))
    now = datetime.fromisoformat(args.now).astimezone(TZ) if args.now else None
    payload = build_payload(old_schedule, new_schedule, now)
    Path(args.output).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
