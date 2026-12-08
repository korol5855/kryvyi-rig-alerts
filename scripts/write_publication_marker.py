#!/usr/bin/env python3
"""Write the per-day Telegram success marker after Telegram confirms delivery."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from detect_schedule_changes import day_is_fully_published, publication_date, semantic_hash


def write_marker(day_key, schedule, directory=Path(".")):
    if not day_is_fully_published(schedule, day_key):
        raise ValueError(f"Refusing to mark incomplete {day_key} schedule as published")
    path = directory / f".telegram-published-{day_key}.sha256"
    marker = {
        "day": day_key,
        "date": publication_date(schedule, day_key),
        "sha256": semantic_hash(schedule, day_key),
    }
    if not marker["date"]:
        raise ValueError(f"Refusing to mark {day_key}: groups do not share one calendar date")
    path.write_text(json.dumps(marker, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("day", choices=("today", "tomorrow"))
    args = parser.parse_args()
    schedule = json.loads(Path("schedule.json").read_text(encoding="utf-8"))
    marker = write_marker(args.day, schedule)
    print(f"Saved Telegram publication marker for {args.day}: {marker}")


if __name__ == "__main__":
    main()
