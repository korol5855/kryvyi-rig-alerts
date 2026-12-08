#!/usr/bin/env python3
"""Remove provisional YASNO weekly forecasts from every persisted schedule snapshot."""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

DEFAULT_FILES = ("schedule.json", "schedule-backup.json", "previous-schedule.json")


def strip_forecasts(data):
    changed = 0
    if not isinstance(data, dict):
        return changed
    for group, group_data in data.items():
        if not isinstance(group_data, dict) or "." not in group:
            continue
        for day_key in ("today", "tomorrow"):
            entry = group_data.get(day_key)
            if not isinstance(entry, dict):
                continue
            if entry.get("forecast") is True or entry.get("source") == "yasno-probable":
                entry["slots"] = []
                entry["status"] = "WaitingForSchedule"
                entry.pop("forecast", None)
                entry.pop("source", None)
                entry.pop("sourceUpdatedOn", None)
                changed += 1
    return changed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--files", nargs="+", default=list(DEFAULT_FILES))
    args = parser.parse_args()
    total = 0
    for name in args.files:
        path = Path(name)
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit(f"Cannot safely sanitize {name}: {exc}")
        count = strip_forecasts(data)
        if count:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
                tmp.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
                temp_name = tmp.name
            os.replace(temp_name, path)
            print(f"{name}: removed {count} provisional weekly forecast entries.")
        total += count
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as stream:
            stream.write(f"forecast_removed={'true' if total else 'false'}\n")
    print(f"Removed {total} provisional entries in total.")


if __name__ == "__main__":
    main()
