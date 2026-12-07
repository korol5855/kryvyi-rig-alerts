#!/usr/bin/env python3
"""Fill only unpublished tomorrow groups from YASNO's weekly probable template."""
import json
from datetime import datetime
from pathlib import Path
import os
import tempfile

SCHEDULE_PATH = Path("schedule.json")
PROBABLE_PATH = Path("probable-outages.json")
GROUPS = [f"{number}.1" for number in range(1, 19)]


def valid_slots(raw):
    if not isinstance(raw, list):
        return []
    result = []
    for slot in raw:
        if not isinstance(slot, dict):
            continue
        try:
            start, end = int(slot["start"]), int(slot["end"])
        except (KeyError, TypeError, ValueError):
            continue
        kind = slot.get("type")
        if 0 <= start < end <= 1440 and kind in ("Definite", "NotPlanned"):
            result.append({"start": start, "end": end, "type": kind})
    result.sort(key=lambda item: (item["start"], item["end"]))
    # Reject overlapping intervals instead of publishing an ambiguous forecast.
    if any(left["end"] > right["start"] for left, right in zip(result, result[1:])):
        return []
    return result


def main():
    try:
        schedule = json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Cannot load current trusted schedule; refusing forecast merge: {type(exc).__name__}: {exc}")
    try:
        probable = json.loads(PROBABLE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"YASNO probable response is invalid JSON ({type(exc).__name__}: {exc}); schedule unchanged.")
        return

    tomorrow_dates = {
        str(schedule.get(group, {}).get("tomorrow", {}).get("date", ""))[:10]
        for group in GROUPS
    }
    if len(tomorrow_dates) != 1 or not next(iter(tomorrow_dates)):
        print("Tomorrow dates are missing or inconsistent; forecast not applied.")
        return
    date_text = next(iter(tomorrow_dates))
    weekday = str(datetime.fromisoformat(date_text).weekday())

    try:
        groups = probable["3"]["dsos"]["301"]["groups"]
    except (KeyError, TypeError):
        print("YASNO probable response has an unexpected structure; leaving schedule unchanged.")
        return

    if not isinstance(groups, dict) or not all(group in groups for group in GROUPS):
        print("YASNO probable response does not contain all 18 groups; leaving schedule unchanged.")
        return
    if not all(isinstance(groups[group], dict) and isinstance(groups[group].get(weekday), list) for group in GROUPS):
        print("YASNO probable response is incomplete for the target weekday; leaving schedule unchanged.")
        return

    filled = 0
    for group in GROUPS:
        entry = schedule[group]["tomorrow"]
        if entry.get("status") in ("ScheduleApplies", "NoOutages", "EmergencyShutdowns"):
            continue
        if entry.get("slots"):
            continue
        slots = valid_slots(groups[group][weekday])
        if not slots:
            continue
        entry["slots"] = slots
        entry["status"] = "WaitingForSchedule"
        entry["source"] = "probable"
        filled += 1

    if filled:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=".", delete=False) as tmp:
            tmp.write(json.dumps(schedule, ensure_ascii=False, separators=(",", ":")) + "\n")
            temp_name = tmp.name
        os.replace(temp_name, SCHEDULE_PATH)
        print(f"Added provisional forecast intervals for {filled} groups ({date_text}, weekday {weekday}).")
    else:
        print("No eligible forecast intervals found; existing schedule left unchanged.")


if __name__ == "__main__":
    main()
