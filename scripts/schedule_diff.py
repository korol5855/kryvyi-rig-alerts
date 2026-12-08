#!/usr/bin/env python3
"""Build visual schedule changes by comparing complete outage intervals."""
from __future__ import annotations


def _outage_intervals(entry):
    """Return merged, known outage intervals in minutes after midnight."""
    if not isinstance(entry, dict):
        return []
    if entry.get("status") == "NoOutages":
        return []
    if entry.get("status") not in {"ScheduleApplies", "WaitingForSchedule"}:
        return []
    slots = entry.get("slots")
    if not isinstance(slots, list):
        return []
    intervals = []
    for slot in slots:
        if not isinstance(slot, dict) or slot.get("type") != "Definite":
            continue
        try:
            start, end = int(slot["start"]), int(slot["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if start < 0 or end > 1440 or start >= end or start % 30 or end % 30:
            continue
        if intervals and intervals[-1][1] == start:
            intervals[-1] = (intervals[-1][0], end)
        else:
            intervals.append((start, end))
    return intervals


def build_diff_items(old_entry, new_entry):
    """Show unchanged outages white, full old intervals red/struck, and full new intervals cyan."""
    valid = {"ScheduleApplies", "WaitingForSchedule", "NoOutages"}
    if not isinstance(old_entry, dict) or not isinstance(new_entry, dict):
        return None
    # A newly generated weekly forecast is a baseline, not a schedule change.
    # Render its outage times in the normal white color until a later update
    # actually changes those intervals.
    if new_entry.get("forecast") is True:
        return None
    # The first complete schedule replaces an empty WaitingForSchedule entry.
    # That is publication, not a change: show every interval in white.
    if old_entry.get("status") == "WaitingForSchedule" and new_entry.get("status") == "ScheduleApplies":
        return None
    if old_entry.get("status") not in valid or new_entry.get("status") not in valid:
        return None
    old_date = str(old_entry.get("date", ""))[:10]
    new_date = str(new_entry.get("date", ""))[:10]
    if not old_date or old_date != new_date:
        return None

    old_intervals = _outage_intervals(old_entry)
    new_intervals = _outage_intervals(new_entry)
    old_set, new_set = set(old_intervals), set(new_intervals)
    removed = [v for v in old_intervals if v not in new_set]
    added = [v for v in new_intervals if v not in old_set]
    unchanged = [v for v in old_intervals if v in new_set]
    if not removed and not added:
        return None

    def item(interval, color, strike, order):
        start, end = interval
        return {
            "text": f"{start // 60:02d}:{start % 60:02d}–{end // 60:02d}:{end % 60:02d}",
            "color": color,
            "strike": strike,
            "sort_start": start,
            "sort_order": order,
        }

    items = (
        [item(v, "#fff0f0", False, 0) for v in unchanged]
        + [item(v, "#ff6b6b", True, 1) for v in removed]
        + [item(v, "#55dcff", False, 2) for v in added]
    )
    # Chronological order; for the same start time, show the old interval
    # immediately before its replacement.
    return sorted(items, key=lambda v: (v["sort_start"], v["sort_order"], v["text"]))
