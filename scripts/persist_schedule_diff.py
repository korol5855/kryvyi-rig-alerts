#!/usr/bin/env python3
"""Persist only the latest schedule update's diff for each day.

When any group's schedule changes for a day, the baseline for every group on
that day advances to the schedule immediately before that update. This clears
older highlights in unaffected groups while highlighting only this update.
Routine polls do not advance the baseline.
"""
from __future__ import annotations

import json
from pathlib import Path

OLD_PATH = Path("old-schedule.json")
CURRENT_PATH = Path("schedule.json")
BASELINE_PATH = Path("previous-schedule.json")
PUBLISHED = {"ScheduleApplies", "NoOutages"}


def day_states(entry):
    states = ["unknown"] * 48
    if not isinstance(entry, dict):
        return states
    if entry.get("status") == "NoOutages":
        return ["on"] * 48
    if entry.get("status") not in {"ScheduleApplies", "WaitingForSchedule"}:
        return states
    for slot in entry.get("slots", []) if isinstance(entry.get("slots"), list) else []:
        if not isinstance(slot, dict):
            continue
        try:
            start, end = int(slot["start"]), int(slot["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if start < 0 or end > 1440 or start >= end or start % 30 or end % 30:
            continue
        state = {"Definite": "off", "NotPlanned": "on"}.get(slot.get("type"))
        if state:
            for index in range(start // 30, end // 30):
                states[index] = state
    return states


def meaningful_change(old_entry, new_entry):
    if not isinstance(new_entry, dict):
        return False
    if not isinstance(old_entry, dict):
        return new_entry.get("status") in PUBLISHED or bool(new_entry.get("slots"))
    old_date = str(old_entry.get("date", ""))[:10]
    new_date = str(new_entry.get("date", ""))[:10]
    if old_date and new_date and old_date != new_date:
        return True
    old_status, new_status = old_entry.get("status"), new_entry.get("status")
    if old_status != new_status and (old_status in PUBLISHED or new_status in PUBLISHED):
        return True
    before, after = day_states(old_entry), day_states(new_entry)
    return any(a != b and b != "unknown" for a, b in zip(before, after))


def load(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def persist_baselines(old, current, previous):
    result = json.loads(json.dumps(previous))
    groups = [
        group for group, value in current.items()
        if isinstance(value, dict) and "." in group
    ]

    for day in ("today", "tomorrow"):
        day_changed = any(
            meaningful_change(
                old.get(group, {}).get(day) if isinstance(old.get(group), dict) else {},
                current.get(group, {}).get(day),
            )
            for group in groups
        )

        for group in groups:
            old_group = old.get(group, {}) if isinstance(old.get(group), dict) else {}
            current_group = current.get(group, {})
            prior_group = previous.get(group, {}) if isinstance(previous.get(group), dict) else {}
            old_entry = old_group.get(day, {})
            new_entry = current_group.get(day, {})
            prior_entry = prior_group.get(day, {})

            old_date = str(old_entry.get("date", ""))[:10] if isinstance(old_entry, dict) else ""
            new_date = str(new_entry.get("date", ""))[:10] if isinstance(new_entry, dict) else ""
            prior_date = str(prior_entry.get("date", ""))[:10] if isinstance(prior_entry, dict) else ""

            result.setdefault(group, {})
            if old_date and new_date and old_date != new_date:
                # A new calendar day starts with no highlights.
                result[group][day] = new_entry
            elif day_changed:
                # Reset every group's baseline for this day to the snapshot
                # immediately before this update. Only changed groups now diff.
                result[group][day] = old_entry if old_date == new_date and old_entry else new_entry
            elif not prior_date or (new_date and prior_date != new_date):
                # Initialize missing baselines without inventing a change.
                result[group][day] = new_entry

    return result


def main():
    old = load(OLD_PATH)
    current = load(CURRENT_PATH)
    previous = load(BASELINE_PATH)
    result = persist_baselines(old, current, previous)
    BASELINE_PATH.write_text(
        json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    print("Latest-update schedule-diff baselines saved.")


if __name__ == "__main__":
    main()
