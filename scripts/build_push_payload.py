#!/usr/bin/env python3
"""Build push-notification payloads from validated semantic schedule changes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from detect_schedule_changes import GROUPS, day_changed, day_is_fully_published, day_states, publication_date, semantic_hash


def build_payload(old_schedule: dict, new_schedule: dict) -> dict:
    changes = []
    for day_key in ("today", "tomorrow"):
        if not day_is_fully_published(new_schedule, day_key):
            continue
        changed_groups = []
        for group in GROUPS:
            old_group = old_schedule.get(group) or {}
            new_entry = (new_schedule.get(group) or {}).get(day_key)
            old_entry = old_group.get(day_key)
            # At midnight, today's schedule may simply be yesterday's already
            # announced "tomorrow" schedule. Do not send the same hours twice.
            rollover_entry = old_group.get("tomorrow") if day_key == "today" else None
            same_rollover = (
                isinstance(rollover_entry, dict)
                and isinstance(new_entry, dict)
                and str(rollover_entry.get("date", ""))[:10] == str(new_entry.get("date", ""))[:10]
                and day_states(rollover_entry) == day_states(new_entry)
            )
            if not same_rollover and day_changed(old_entry, new_entry):
                changed_groups.append(group)
        if changed_groups:
            changes.append({
                "day": day_key,
                "date": publication_date(new_schedule, day_key),
                "groups": changed_groups,
                "hash": semantic_hash(new_schedule, day_key)
            })
    return {"changes": changes}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--old", default="old-schedule.json")
    parser.add_argument("--new", default="schedule.json")
    parser.add_argument("--output", default="push-payload.json")
    args = parser.parse_args()

    old_schedule = json.loads(Path(args.old).read_text(encoding="utf-8"))
    new_schedule = json.loads(Path(args.new).read_text(encoding="utf-8"))
    payload = build_payload(old_schedule, new_schedule)
    Path(args.output).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
