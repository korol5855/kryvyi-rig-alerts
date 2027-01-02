#!/usr/bin/env python3
"""Decide whether schedule JSON files contain a real schedule change.

Source timestamps and polling metadata are deliberately excluded. Only the
calendar date, publication status and 48 half-hour states can trigger a commit.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

GROUPS = tuple(f"{n}.1" for n in range(1, 19))
DAYS = ("today", "tomorrow")


def load(path: str) -> dict:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def entry_signature(entry):
    if not isinstance(entry, dict):
        return None
    status = entry.get("status", "")
    states = ["unknown"] * 48
    if status == "NoOutages":
        states = ["on"] * 48
    elif status in {"ScheduleApplies", "WaitingForSchedule"}:
        for slot in entry.get("slots", []) if isinstance(entry.get("slots"), list) else []:
            if not isinstance(slot, dict):
                continue
            try:
                start, end = slot["start"], slot["end"]
            except KeyError:
                continue
            if (isinstance(start, bool) or not isinstance(start, int)
                    or isinstance(end, bool) or not isinstance(end, int)
                    or start < 0 or end > 1440 or start >= end
                    or start % 30 or end % 30):
                continue
            state = {"Definite": "off", "NotPlanned": "on"}.get(slot.get("type"))
            if state:
                for index in range(start // 30, end // 30):
                    states[index] = state
    return (str(entry.get("date", ""))[:10], status, tuple(states))


def schedule_signature(data):
    result = {}
    for group in GROUPS:
        group_data = data.get(group, {}) if isinstance(data, dict) else {}
        group_data = group_data if isinstance(group_data, dict) else {}
        result[group] = {
            day: entry_signature(group_data.get(day))
            for day in DAYS
        }
    emergency = data.get("emergencyStatus") if isinstance(data, dict) else None
    result["__emergency__"] = (
        bool(emergency.get("active")),
        str(emergency.get("date", ""))[:10],
        emergency.get("manual") is True,
        str(emergency.get("manualAction", "")),
        str(emergency.get("manualRequestedAt", "")),
        str(emergency.get("manualRequestId", "")),
    ) if isinstance(emergency, dict) else (False, "", False, "", "", "")
    return result


def has_meaningful_change(old_schedule, new_schedule, old_previous=None, new_previous=None):
    if schedule_signature(old_schedule) != schedule_signature(new_schedule):
        return True
    if old_previous is not None or new_previous is not None:
        if schedule_signature(old_previous or {}) != schedule_signature(new_previous or {}):
            return True
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--old-schedule", default="old-schedule.json")
    parser.add_argument("--new-schedule", default="schedule.json")
    parser.add_argument("--old-previous", default="old-previous-schedule.json")
    parser.add_argument("--new-previous", default="previous-schedule.json")
    args = parser.parse_args()

    changed = has_meaningful_change(
        load(args.old_schedule), load(args.new_schedule),
        load(args.old_previous), load(args.new_previous),
    )
    print("A semantic schedule change was detected." if changed else
          "No semantic schedule change; timestamps and polling metadata are ignored.")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as stream:
            stream.write(f"needed={'true' if changed else 'false'}\n")


if __name__ == "__main__":
    main()
