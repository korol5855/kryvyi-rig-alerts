#!/usr/bin/env python3
"""Detect independently publishable today/tomorrow schedules using Telegram success markers."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

PUBLISHED = {"ScheduleApplies", "NoOutages"}
GROUPS = tuple(f"{number}.1" for number in range(1, 19))
TZ = ZoneInfo("Europe/Kyiv")


def day_states(entry):
    states = ["unknown"] * 48
    if not isinstance(entry, dict):
        return states
    if entry.get("status") == "NoOutages":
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
    """Compare two snapshots for persistent website diff-baseline updates."""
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


def semantic_hash(schedule, day_key):
    normalized = {}
    for group in GROUPS:
        entry = schedule.get(group, {}).get(day_key, {}) if isinstance(schedule, dict) else {}
        if not isinstance(entry, dict):
            continue
        normalized[group] = {
            "date": str(entry.get("date", ""))[:10],
            "status": entry.get("status", ""),
            "states": day_states(entry),
        }
    raw = json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def day_is_fully_published(schedule, day_key):
    """Require one complete, confirmed entry for every group on the correct calendar date."""
    if not isinstance(schedule, dict):
        return False
    dates = set()
    for group in GROUPS:
        group_data = schedule.get(group)
        if not isinstance(group_data, dict):
            return False
        entry = group_data.get(day_key)
        if not isinstance(entry, dict) or entry.get("status") not in PUBLISHED:
            return False
        day = str(entry.get("date", ""))[:10]
        if len(day) != 10:
            return False
        dates.add(day)
        if entry["status"] == "NoOutages":
            continue
        slots = entry.get("slots")
        if not isinstance(slots, list) or not slots:
            return False
        cursor = 0
        for slot in slots:
            if not isinstance(slot, dict):
                return False
            start, end, kind = slot.get("start"), slot.get("end"), slot.get("type")
            if (isinstance(start, bool) or not isinstance(start, int)
                    or isinstance(end, bool) or not isinstance(end, int)
                    or start != cursor or end <= start or end > 1440
                    or start % 30 or end % 30
                    or kind not in {"Definite", "NotPlanned"}):
                return False
            cursor = end
        if cursor != 1440:
            return False
    expected = datetime.now(TZ).date() + (timedelta(days=1) if day_key == "tomorrow" else timedelta())
    return dates == {expected.isoformat()}


def tomorrow_is_fully_published(schedule):
    """Backward-compatible alias used by older validators and diagnostics."""
    return day_is_fully_published(schedule, "tomorrow")


def publication_date(schedule, day_key):
    dates = {
        str(schedule[group][day_key].get("date", ""))[:10]
        for group in GROUPS
        if isinstance(schedule.get(group), dict)
        and isinstance(schedule[group].get(day_key), dict)
    }
    return next(iter(dates)) if len(dates) == 1 else ""


def marker_matches(marker_value, day_key, schedule_date, current_hash):
    """Match a successful publication to this exact day and schedule.

    JSON markers bind the hash to its day/date. Legacy plain hashes remain
    readable during migration, but only suppress a post on an exact hash match.
    """
    if not marker_value:
        return False
    try:
        marker = json.loads(marker_value)
    except (TypeError, json.JSONDecodeError):
        return marker_value.strip() == current_hash
    if not isinstance(marker, dict):
        return False
    # At midnight, yesterday's "tomorrow" becomes today's schedule. Treat
    # that as already published when the calendar date and all 48 half-hour
    # states are identical; a date rollover alone is not a schedule change.
    same_day = marker.get("day") == day_key
    rollover = {marker.get("day"), day_key} == {"today", "tomorrow"}
    return (
        (same_day or rollover)
        and marker.get("date") == schedule_date
        and marker.get("sha256") == current_hash
    )


def publication_plan(schedule, published_hashes):
    changed = {}
    hashes = {}
    for day_key in ("today", "tomorrow"):
        hashes[day_key] = semantic_hash(schedule, day_key)
        complete = day_is_fully_published(schedule, day_key)
        day = publication_date(schedule, day_key) if complete else ""
        already_published = any(
            marker_matches(published_hashes.get(marker_day, ""), day_key, day, hashes[day_key])
            for marker_day in ("today", "tomorrow")
        )
        changed[day_key] = complete and not already_published
        if not complete:
            print(f"{day_key}: no complete confirmed schedule for all 18 groups; publication skipped.")
        elif changed[day_key]:
            print(f"{day_key}: first confirmed schedule for {day} or real outage-hour changes; Telegram publication queued.")
        else:
            print(f"{day_key}: same calendar date and outage hours already published (including midnight rollover); skipped.")
    return changed, hashes


def main():
    schedule = json.loads(Path("schedule.json").read_text(encoding="utf-8"))
    published_hashes = {}
    for day_key in ("today", "tomorrow"):
        marker = Path(f".telegram-published-{day_key}.sha256")
        published_hashes[day_key] = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""

    changed, hashes = publication_plan(schedule, published_hashes)
    output = {
        "today_changed": str(changed["today"]).lower(),
        "tomorrow_changed": str(changed["tomorrow"]).lower(),
        "today_hash": hashes["today"],
        "tomorrow_hash": hashes["tomorrow"],
        "changed": str(any(changed.values())).lower(),
    }
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as stream:
            for key, value in output.items():
                stream.write(f"{key}={value}\n")
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
