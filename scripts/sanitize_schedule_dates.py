#!/usr/bin/env python3
"""Keep the public schedule's today/tomorrow keys aligned to Kyiv calendar dates."""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Kyiv")
GROUPS = tuple(f"{number}.1" for number in range(1, 19))


def entry_date(entry: object) -> str | None:
    if not isinstance(entry, dict):
        return None
    value = entry.get("date")
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        return None


def waiting_entry(expected: date) -> dict:
    return {
        "slots": [],
        "date": datetime.combine(expected, time.min, TZ).isoformat(),
        "status": "WaitingForSchedule",
    }


def normalize_schedule(data: dict, today: date | None = None) -> tuple[dict, list[str]]:
    """Promote a valid previous 'tomorrow' at midnight and clear every stale day key."""
    current = today or datetime.now(TZ).date()
    expected = {
        "today": current,
        "tomorrow": current + timedelta(days=1),
    }
    changed: list[str] = []

    for group in GROUPS:
        group_data = data.get(group)
        if not isinstance(group_data, dict):
            continue

        # At midnight, yesterday's 'tomorrow' becomes today's schedule. Preserve it
        # instead of blanking it merely because the old 'today' key rolled over.
        if (
            entry_date(group_data.get("today")) != expected["today"].isoformat()
            and entry_date(group_data.get("tomorrow")) == expected["today"].isoformat()
        ):
            group_data["today"] = dict(group_data["tomorrow"])
            changed.append(f"{group}.today: promoted previous tomorrow")

        for day_key, wanted in expected.items():
            if entry_date(group_data.get(day_key)) == wanted.isoformat():
                continue
            group_data[day_key] = waiting_entry(wanted)
            changed.append(f"{group}.{day_key}: cleared stale date; waiting for {wanted.isoformat()}")

    return data, changed


def write_atomic(path: Path, data: dict) -> None:
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False, separators=(",", ":"))
        tmp.write("\\n")
        temp_name = tmp.name
    os.replace(temp_name, path)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default="schedule.json")
    parser.add_argument("--today", help="Override Kyiv date (YYYY-MM-DD), mainly for tests.")
    args = parser.parse_args()

    path = Path(args.file)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Cannot normalize schedule dates in {path}: {type(exc).__name__}: {exc}")
    if not isinstance(data, dict):
        raise SystemExit("Cannot normalize schedule dates: top-level value is not an object.")

    override = date.fromisoformat(args.today) if args.today else None
    data, changes = normalize_schedule(data, override)
    if changes:
        write_atomic(path, data)
        print(f"Normalized {len(changes)} stale schedule date field(s).")
        for change in changes:
            print(change)
    else:
        print("All today/tomorrow entries already match Kyiv calendar dates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
