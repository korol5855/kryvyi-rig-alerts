#!/usr/bin/env python3
"""Merge only complete YASNO days into the trusted schedule, preserving other days."""
from __future__ import annotations
import argparse, json, os, tempfile
from datetime import datetime
from pathlib import Path
from detect_schedule_changes import GROUPS, day_is_fully_published

PROTECTED = {"EmergencyShutdowns"}

def parse_time(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        result = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return result if result.tzinfo is not None else None

def entry_time(group_data, entry):
    return parse_time(entry.get("sourceUpdatedOn") or group_data.get("updatedOn"))

def merge_day(current, incoming, day_key):
    if not day_is_fully_published(incoming, day_key):
        return False, "incoming day is not complete for all 18 groups"
    dtek_marker = Path("dtek-primary-days.txt")
    if dtek_marker.is_file():
        primary_days = {line.strip() for line in dtek_marker.read_text(encoding="utf-8").splitlines() if line.strip()}
        if day_key in primary_days:
            return False, "complete primary DTEK snapshot was accepted in this run"

    entries = [incoming[g][day_key] for g in GROUPS]
    dates = {str(entry.get("date", ""))[:10] for entry in entries}
    if len(dates) != 1:
        return False, "incoming groups do not share one calendar date"
    candidate_times = [entry_time(incoming[g], incoming[g][day_key]) for g in GROUPS]
    if any(value is None for value in candidate_times):
        return False, "incoming source timestamp is missing or invalid"
    candidate_time = min(candidate_times)
    published = []
    for group in GROUPS:
        group_data = current.get(group)
        if not isinstance(group_data, dict):
            continue
        entry = group_data.get(day_key)
        if not isinstance(entry, dict):
            continue
        if entry.get("status") in PROTECTED:
            return False, f"{group} has a protected emergency status"
        if entry.get("status") in {"ScheduleApplies", "NoOutages"}:
            published.append((group, group_data, entry))
    if published:
        current_times = [entry_time(group_data, entry) for _, group_data, entry in published]
        if any(value is None for value in current_times):
            return False, "existing published data has no comparable source timestamp"
        newest_current = max(current_times)
        if candidate_time <= newest_current:
            return False, "incoming snapshot is not newer than current published data"
    for group in GROUPS:
        current.setdefault(group, {})[day_key] = dict(incoming[group][day_key])
        current[group][day_key]["source"] = "yasno"
        current[group][day_key]["sourceUpdatedOn"] = candidate_time.isoformat()
    return True, "accepted complete snapshot for " + next(iter(dates))

def merge_files(incoming_path, target_path):
    incoming = json.loads(Path(incoming_path).read_text(encoding="utf-8"))
    current = json.loads(Path(target_path).read_text(encoding="utf-8"))
    changed_days = []
    for day_key in ("today", "tomorrow"):
        changed, reason = merge_day(current, incoming, day_key)
        print(f"{day_key}: {reason}")
        if changed:
            changed_days.append(day_key)
    if changed_days:
        target = Path(target_path)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, delete=False) as tmp:
            json.dump(current, tmp, ensure_ascii=False, separators=(",", ":"))
            tmp.write("\n")
            temp_name = tmp.name
        os.replace(temp_name, target)
    return changed_days

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--incoming", default="schedule-primary.json")
    parser.add_argument("--target", default="schedule.json")
    args = parser.parse_args()
    try:
        changed = merge_files(args.incoming, args.target)
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        raise SystemExit(f"YASNO merge failed safely: {type(exc).__name__}: {exc}")
    print("Merged complete days: " + (", ".join(changed) if changed else "none"))

if __name__ == "__main__":
    main()
