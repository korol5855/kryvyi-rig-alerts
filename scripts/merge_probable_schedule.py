#!/usr/bin/env python3
"""Fill an unpublished tomorrow schedule from YASNO's weekly probable template."""
import json
from datetime import datetime
from pathlib import Path

schedule_path = Path("schedule.json")
probable_path = Path("probable-outages.json")

schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
probable = json.loads(probable_path.read_text(encoding="utf-8"))

tomorrow_entry = next(
    (item.get("tomorrow") for item in schedule.values()
     if isinstance(item, dict) and item.get("tomorrow", {}).get("date")),
    None,
)
if not tomorrow_entry:
    raise SystemExit("Cannot determine tomorrow date in planned schedule")

if tomorrow_entry.get("slots"):
    print("YASNO planned-outages already contains tomorrow slots; keeping them.")
    raise SystemExit(0)

date_value = datetime.fromisoformat(tomorrow_entry["date"])
weekday = str(date_value.weekday())  # YASNO: Monday=0 ... Sunday=6

try:
    groups = probable["3"]["dsos"]["301"]["groups"]
except (KeyError, TypeError):
    print("Probable-outages response has an unexpected structure; leaving tomorrow unchanged.")
    raise SystemExit(0)

filled = 0
for group, entry in schedule.items():
    if not isinstance(entry, dict) or "tomorrow" not in entry:
        continue
    day_slots = groups.get(group, {}).get(weekday, [])
    if not isinstance(day_slots, list) or not day_slots:
        continue
    # Keep only valid time intervals and known outage slot types.
    slots = []
    for slot in day_slots:
        if not isinstance(slot, dict):
            continue
        try:
            start, end = int(slot["start"]), int(slot["end"])
        except (KeyError, TypeError, ValueError):
            continue
        kind = slot.get("type")
        if 0 <= start < end <= 1440 and kind in ("Definite", "NotPlanned"):
            slots.append({"start": start, "end": end, "type": kind})
    if slots:
        entry["tomorrow"]["slots"] = slots
        entry["tomorrow"]["status"] = "WaitingForSchedule"
        entry["tomorrow"]["source"] = "probable"
        filled += 1

if filled:
    schedule_path.write_text(
        json.dumps(schedule, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    print(f"Added provisional weekly forecast slots for tomorrow to {filled} groups (weekday {weekday}).")
else:
    print(f"No probable slots found for weekday {weekday}; tomorrow remains unpublished.")
