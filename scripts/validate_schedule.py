#!/usr/bin/env python3
"""Validate the stable 18-group / 48-half-hour schedule contract."""
from __future__ import annotations
import argparse, json, re, sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Kyiv")
GROUPS = {f"{n}.1" for n in range(1, 19)}
DAYS = ("today", "tomorrow")
ALLOWED_SLOT_TYPES = {"Definite", "NotPlanned"}
ALLOWED_STATUSES = {"ScheduleApplies", "NoOutages", "EmergencyShutdowns", "WaitingForSchedule"}

class ValidationError(Exception):
    pass

def fail(message):
    raise ValidationError(message)

def parse_date(value, label):
    if not isinstance(value, str) or not value.strip():
        fail(f"{label}: missing ISO date")
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        fail(f"{label}: invalid date {value!r}")

def validate_slots(slots, label, status):
    if not isinstance(slots, list):
        fail(f"{label}: slots must be an array")
    if not slots:
        if status not in {"WaitingForSchedule", "NoOutages", "EmergencyShutdowns"}:
            fail(f"{label}: empty slots with status {status!r}")
        return 0
    intervals = []
    for index, slot in enumerate(slots):
        if not isinstance(slot, dict):
            fail(f"{label}: slot #{index + 1} is not an object")
        start, end, kind = slot.get("start"), slot.get("end"), slot.get("type")
        if isinstance(start, bool) or not isinstance(start, int):
            fail(f"{label}: slot #{index + 1} has invalid start")
        if isinstance(end, bool) or not isinstance(end, int):
            fail(f"{label}: slot #{index + 1} has invalid end")
        if not 0 <= start < end <= 1440:
            fail(f"{label}: slot #{index + 1} is outside 00:00–24:00")
        if start % 30 or end % 30:
            fail(f"{label}: slot #{index + 1} is not aligned to a half-hour boundary")
        if kind not in ALLOWED_SLOT_TYPES:
            fail(f"{label}: slot #{index + 1} has unknown type {kind!r}")
        intervals.append((start, end))
    if intervals != sorted(intervals):
        fail(f"{label}: slots are not chronological")
    if status == "ScheduleApplies" and (intervals[0][0] != 0 or intervals[-1][1] != 1440):
        fail(f"{label}: published schedule does not cover the full day")
    for previous, current in zip(intervals, intervals[1:]):
        if previous[1] != current[0]:
            fail(f"{label}: gap or overlap between {previous[1]} and {current[0]}")
    return len(intervals)

def validate(path, mode):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"cannot read valid JSON from {path}: {exc}")
    if not isinstance(data, dict):
        fail("top-level schedule must be an object")
    actual = {key for key in data if re.fullmatch(r"\d+\.\d+", key)}
    missing = sorted(GROUPS - actual, key=lambda x: int(x.split(".")[0]))
    extra = sorted(actual - GROUPS)
    if missing or extra:
        fail(f"group set mismatch; missing={missing}, unexpected={extra}")
    today = datetime.now(TZ).date()
    expected = {"today": today, "tomorrow": today + timedelta(days=1)}
    slot_count, published_today = 0, 0
    dates_by_day = {day_key: set() for day_key in DAYS}
    for group in sorted(GROUPS, key=lambda x: int(x.split(".")[0])):
        group_data = data.get(group)
        if not isinstance(group_data, dict):
            fail(f"group {group}: entry is not an object")
        for day_key in DAYS:
            entry = group_data.get(day_key)
            label = f"group {group} / {day_key}"
            if not isinstance(entry, dict):
                fail(f"{label}: missing day entry")
            actual_date = parse_date(entry.get("date"), label)
            dates_by_day[day_key].add(actual_date)
            if mode == "incoming" and actual_date != expected[day_key]:
                fail(f"{label}: expected {expected[day_key]}, got {actual_date}")
            status = entry.get("status")
            if status not in ALLOWED_STATUSES:
                fail(f"{label}: unsupported status {status!r}")
            slot_count += validate_slots(entry.get("slots"), label, status)
            if status == "NoOutages" and entry["slots"]:
                fail(f"{label}: NoOutages must not contain time slots")
            if status == "ScheduleApplies" and not entry["slots"]:
                fail(f"{label}: ScheduleApplies must contain a complete day")
            if status == "EmergencyShutdowns" and any(
                slot.get("type") == "NotPlanned" for slot in entry["slots"]
            ):
                fail(f"{label}: EmergencyShutdowns cannot claim planned power availability")
            if day_key == "today" and (status != "WaitingForSchedule" or bool(entry["slots"])):
                published_today += 1
    for day_key, dates in dates_by_day.items():
        if len(dates) != 1:
            fail(f"{day_key}: group dates are inconsistent: {sorted(map(str, dates))}")
    if mode == "incoming" and published_today == 0:
        fail("incoming payload contains no published data for today")
    return len(actual), slot_count

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default="schedule.json")
    parser.add_argument("--mode", choices=("structural", "incoming"), default="structural")
    args = parser.parse_args()
    try:
        groups, slots = validate(Path(args.file), args.mode)
    except ValidationError as exc:
        print(f"INVALID SCHEDULE: {exc}", file=sys.stderr)
        return 1
    print(f"Valid schedule: {groups} groups, {slots} slots ({args.mode}).")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
