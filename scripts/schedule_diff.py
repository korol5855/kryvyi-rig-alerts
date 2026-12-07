#!/usr/bin/env python3
"""Build visual schedule changes from 48 half-hour states."""
from __future__ import annotations


def _states(entry):
    states = [None] * 48
    if not isinstance(entry, dict):
        return states
    if entry.get("status") == "NoOutages":
        return ["on"] * 48
    if entry.get("status") not in {"ScheduleApplies", "WaitingForSchedule"}:
        return states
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


def build_diff_items(old_entry, new_entry):
    """Return unchanged (white), removed (red/struck), and added (cyan) outage runs.

    Unknown half-hours are deliberately ignored; they are never treated as power
    being on or off. A diff is returned only when at least one known state changed.
    """
    valid = {"ScheduleApplies", "WaitingForSchedule", "NoOutages"}
    if not isinstance(old_entry, dict) or not isinstance(new_entry, dict):
        return None
    if old_entry.get("status") not in valid or new_entry.get("status") not in valid:
        return None
    old_date = str(old_entry.get("date", ""))[:10]
    new_date = str(new_entry.get("date", ""))[:10]
    if not old_date or old_date != new_date:
        return None

    before, after = _states(old_entry), _states(new_entry)
    kinds = []
    changed = False
    for old, new in zip(before, after):
        if old is None or new is None:
            kinds.append(None)
        elif old == new:
            kinds.append("unchanged" if new == "off" else None)
        elif old == "off" and new == "on":
            kinds.append("removed")
            changed = True
        elif old == "on" and new == "off":
            kinds.append("added")
            changed = True
        else:
            kinds.append(None)

    if not changed:
        return None

    palette = {
        "unchanged": ("#fff0f0", False, 0),
        "removed": ("#d99a9a", True, 0),
        "added": ("#55dcff", False, 1),
    }
    items = []
    index = 0
    while index < 48:
        kind = kinds[index]
        if kind is None:
            index += 1
            continue
        end_index = index + 1
        while end_index < 48 and kinds[end_index] == kind:
            end_index += 1
        start_minutes, end_minutes = index * 30, end_index * 30
        color, strike, order = palette[kind]
        items.append({
            "text": f"{start_minutes // 60:02d}:{start_minutes % 60:02d}–{end_minutes // 60:02d}:{end_minutes % 60:02d}",
            "color": color,
            "strike": strike,
            "sort_start": start_minutes,
            "sort_order": order,
        })
        index = end_index

    return items
