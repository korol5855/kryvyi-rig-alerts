#!/usr/bin/env python3
"""Compare outage schedules as 48 half-hour states; detect newly known slots safely."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path

PUBLISHED = {"ScheduleApplies", "NoOutages"}
GROUPS = tuple(f"{number}.1" for number in range(1, 19))


def day_states(entry):
    states = ["unknown"] * 48
    if not isinstance(entry, dict):
        return states
    status = entry.get("status")
    if status == "NoOutages":
        return ["on"] * 48
    slots = entry.get("slots")
    if not isinstance(slots, list):
        return states
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        try:
            start, end = int(slot["start"]), int(slot["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if start < 0 or end > 1440 or start >= end or start % 30 or end % 30:
            continue
        state = {"Definite": "off", "NotPlanned": "on"}.get(slot.get("type"))
        if state is None:
            continue
        for index in range(start // 30, end // 30):
            if 0 <= index < 48:
                states[index] = state
    return states


def day_changed(old_entry, new_entry):
    if not isinstance(new_entry, dict):
        return False
    if not isinstance(old_entry, dict):
        return new_entry.get("status") in PUBLISHED or bool(new_entry.get("slots"))
    old_date = str(old_entry.get("date", ""))[:10]
    new_date = str(new_entry.get("date", ""))[:10]
    if old_date and new_date and old_date != new_date:
        return True
    old_status = old_entry.get("status")
    new_status = new_entry.get("status")
    if old_status != new_status and (old_status in PUBLISHED or new_status in PUBLISHED):
        return True
    before = day_states(old_entry)
    after = day_states(new_entry)
    # Newly known states are real publication/update events and must trigger Telegram.
    # A transition to unknown is ignored so incomplete upstream data cannot
    # replace a previously published schedule with an empty-looking one.
    return any(a != b and b != "unknown" for a, b in zip(before, after))


def semantic_hash(schedule, day_key):
    normalized = {}
    for group in sorted(schedule):
        if group.count(".") != 1:
            continue
        entry = schedule.get(group, {}).get(day_key, {})
        if not isinstance(entry, dict):
            continue
        normalized[group] = {
            "date": str(entry.get("date", ""))[:10],
            "status": entry.get("status", ""),
            "states": day_states(entry),
        }
    raw = json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def tomorrow_is_fully_published(schedule):
    """True only when every one of the 18 groups has a published tomorrow entry."""
    return isinstance(schedule, dict) and all(
        isinstance(schedule.get(group), dict)
        and isinstance(schedule[group].get("tomorrow"), dict)
        and schedule[group]["tomorrow"].get("status") in PUBLISHED
        and bool(schedule[group]["tomorrow"].get("slots")
                 or schedule[group]["tomorrow"].get("status") == "NoOutages")
        for group in GROUPS
    )


def main():
    try:
        old = json.loads(Path("old-schedule.json").read_text(encoding="utf-8"))
        if not isinstance(old, dict):
            old = {}
    except (OSError, json.JSONDecodeError):
        old = {}
    current = json.loads(Path("schedule.json").read_text(encoding="utf-8"))
    changed = {}
    for day_key in ("today", "tomorrow"):
        changed[day_key] = any(
            day_changed(old.get(group, {}).get(day_key), current.get(group, {}).get(day_key))
            for group in current
            if isinstance(current.get(group), dict)
        )

    tomorrow_hash = semantic_hash(current, "tomorrow")
    # A partial forecast must never trigger a Telegram bulletin.
    tomorrow_published = tomorrow_is_fully_published(current)
    published_hash = Path(".telegram-published-tomorrow.sha256")
    previous_hash = published_hash.read_text(encoding="utf-8").strip() if published_hash.exists() else ""
    if tomorrow_published and tomorrow_hash != previous_hash:
        changed["tomorrow"] = True
        print("Tomorrow schedule is newly published or semantically changed.")
    elif not tomorrow_published:
        changed["tomorrow"] = False
        print("Tomorrow has no published schedule; Telegram publication skipped.")

    any_changed = changed["today"] or changed["tomorrow"]
    # If both days change together, publish today first. Tomorrow remains pending
    # by its independent hash marker and is sent on the next scheduled pass.
    target_day = "today" if changed["today"] else "tomorrow"
    output = {
        "today_changed": str(changed["today"]).lower(),
        "tomorrow_changed": str(changed["tomorrow"]).lower(),
        "tomorrow_hash": tomorrow_hash,
        "changed": str(any_changed).lower(),
        "target_day": target_day,
    }
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as stream:
            for key, value in output.items():
                stream.write(f"{key}={value}\n")
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
