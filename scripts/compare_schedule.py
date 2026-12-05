#!/usr/bin/env python3
"""Build a Telegram HTML summary of meaningful changes to today's outage schedule."""
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path

PREVIOUS = Path(sys.argv[1] if len(sys.argv) > 1 else "previous-schedule.json")
CURRENT = Path(sys.argv[2] if len(sys.argv) > 2 else "schedule.json")

def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

def day(entry):
    value = entry.get("date")
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None

def outage_intervals(entry):
    status = entry.get("status")
    if status == "NoOutages":
        return []
    if status == "EmergencyShutdowns":
        return ["__EMERGENCY__"]
    if status != "ScheduleApplies":
        return None

    slots = entry.get("slots")
    if not isinstance(slots, list):
        return None

    intervals = []
    for slot in sorted(slots, key=lambda item: int(item.get("start", 0))):
        if slot.get("type") != "Definite":
            continue
        start, end = int(slot["start"]), int(slot["end"])
        if intervals and intervals[-1][1] == start:
            intervals[-1] = (intervals[-1][0], end)
        else:
            intervals.append((start, end))
    return intervals

def fmt(minutes):
    minutes = int(minutes)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"

def display(value):
    if value is None:
        return "Немає підтвердженого графіка"
    if value == ["__EMERGENCY__"]:
        return "Екстрені відключення"
    if not value:
        return "Без планових відключень"
    return ", ".join(f"{fmt(start)}–{fmt(end)}" for start, end in value)

previous = load(PREVIOUS)
current = load(CURRENT)
groups = sorted(
    (key for key in current if re.fullmatch(r"\d+\.\d+", key)),
    key=lambda key: tuple(int(part) for part in key.split("."))
)

changes = []
for group in groups:
    old_entry = previous.get(group, {}).get("today", {})
    new_entry = current.get(group, {}).get("today", {})
    old_day, new_day = day(old_entry), day(new_entry)
    if not old_day or not new_day or old_day != new_day:
        continue

    old_value = outage_intervals(old_entry)
    new_value = outage_intervals(new_entry)
    if old_value is None or new_value is None or old_value == new_value:
        continue

    changes.append(
        f"<b>Група {html.escape(group)}</b>\n"
        f"Було: <s>{html.escape(display(old_value))}</s>\n"
        f"Стало: <b>{html.escape(display(new_value))}</b>"
    )

if changes:
    print("<b>🔄 Що змінилося в графіку</b>\n\n" + "\n\n".join(changes))
