#!/usr/bin/env python3
"""Merge YASNO's weekly probable-outages response into unpublished tomorrow data."""
import json
from datetime import datetime
from pathlib import Path
import os
import tempfile

SCHEDULE_PATH = Path("schedule.json")
PROBABLE_PATH = Path("probable-outages.json")
GROUPS = [f"{number}.1" for number in range(1, 19)]


def extract_weekday_slots(group_payload, weekday):
    """YASNO shape: groups[group].slots[weekday] -> intervals."""
    if not isinstance(group_payload, dict):
        return None
    slots_by_day = group_payload.get("slots")
    if not isinstance(slots_by_day, dict):
        return None
    slots = slots_by_day.get(weekday)
    return slots if isinstance(slots, list) else None


def valid_slots(raw):
    if not isinstance(raw, list) or not raw:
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
        if not (0 <= start < end <= 1440):
            continue
        # "Possible" is an unconfirmed outage interval. Do not publish it as
        # a definite blackout; keep the interval in the schedule as not planned.
        if kind == "Possible":
            kind = "NotPlanned"
        if kind in ("Definite", "NotPlanned"):
            result.append({"start": start, "end": end, "type": kind})
    result.sort(key=lambda item: (item["start"], item["end"]))
    if result[0]["start"] != 0 or result[-1]["end"] != 1440:
        return []
    if any(left["end"] != right["start"] for left, right in zip(result, result[1:])):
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

    dates = {str(schedule.get(group, {}).get("tomorrow", {}).get("date", ""))[:10] for group in GROUPS}
    if len(dates) != 1 or not next(iter(dates)):
        print("Tomorrow dates are missing or inconsistent; forecast not applied.")
        return
    date_text = next(iter(dates))
    weekday = str(datetime.fromisoformat(date_text).weekday())

    try:
        groups = probable["3"]["dsos"]["301"]["groups"]
    except (KeyError, TypeError):
        print("YASNO probable response has an unexpected structure; leaving schedule unchanged.")
        return
    if not isinstance(groups, dict) or not all(group in groups for group in GROUPS):
        print("YASNO probable response does not contain all 18 groups; leaving schedule unchanged.")
        return

    extracted = {group: extract_weekday_slots(groups[group], weekday) for group in GROUPS}
    if not all(isinstance(value, list) and value for value in extracted.values()):
        missing = [group for group, value in extracted.items() if not isinstance(value, list) or not value]
        print(f"YASNO forecast missing weekday {weekday} intervals for: {', '.join(missing)}; schedule unchanged.")
        return

    updates = {}
    for group, raw in extracted.items():
        slots = valid_slots(raw)
        if not slots:
            print(f"YASNO forecast intervals for {group} are incomplete or invalid; schedule unchanged.")
            return
        updates[group] = slots

    filled = 0
    for group in GROUPS:
        entry = schedule[group]["tomorrow"]
        if entry.get("status") in ("ScheduleApplies", "NoOutages", "EmergencyShutdowns") and entry.get("slots"):
            continue
        entry["slots"] = updates[group]
        entry["status"] = "ScheduleApplies"
        entry["source"] = "yasno-probable"
        entry["forecast"] = True
        filled += 1

    if filled:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=".", delete=False) as tmp:
            tmp.write(json.dumps(schedule, ensure_ascii=False, separators=(",", ":")) + "\n")
            temp_name = tmp.name
        os.replace(temp_name, SCHEDULE_PATH)
        print(f"Applied YASNO provisional forecast to {filled} groups ({date_text}, weekday {weekday}); Possible intervals are not shown as confirmed outages.")
    else:
        print("No eligible forecast intervals found; existing schedule left unchanged.")


if __name__ == "__main__":
    main()
