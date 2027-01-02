#!/usr/bin/env python3
"""Apply an authenticated administrator emergency-status command to schedule.json."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Kyiv")
PATH = Path("schedule.json")


def parse_requested_at(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("requested_at must include a timezone")
    return parsed.astimezone(TZ)


def apply_manual_emergency(schedule: dict, action: str, requested_at: datetime, request_id: str = "") -> dict:
    if action not in {"activate", "deactivate"}:
        raise ValueError("action must be activate or deactivate")
    if not isinstance(schedule, dict):
        raise ValueError("schedule must be a JSON object")

    current = schedule.get("emergencyStatus")
    current = current if isinstance(current, dict) else {}
    current_active = current.get("active") is True
    existing_date = str(current.get("date") or "")[:10]
    date_text = (
        existing_date if current_active and existing_date
        else requested_at.date().isoformat()
    )

    # Retain the active event's date on manual cancellation so the resulting
    # global push is tied to the same emergency episode. A fresh activation
    # after a previous cancellation starts a new event dated today.
    if action == "activate":
        updated = {
            "active": True,
            "date": date_text,
            "updatedOn": requested_at.isoformat(),
            "source": "Ручне керування адміном",
            "manual": True,
            "manualAction": "activate",
            "manualRequestedAt": requested_at.isoformat(),
            "manualRequestId": request_id,
        }
    else:
        updated = {
            **current,
            "active": False,
            "date": date_text,
            "cancelledOn": requested_at.isoformat(),
            "cancelledBy": "Ручне керування адміном",
            "source": "Ручне керування адміном",
            "manual": True,
            "manualAction": "deactivate",
            "manualRequestedAt": requested_at.isoformat(),
            "manualRequestId": request_id,
        }

    schedule["emergencyStatus"] = updated
    return schedule


def main() -> None:
    action = os.environ.get("MANUAL_EMERGENCY_ACTION", "").strip().lower()
    requested_raw = os.environ.get("MANUAL_EMERGENCY_REQUESTED_AT", "").strip()
    requested_at = parse_requested_at(requested_raw)
    schedule = json.loads(PATH.read_text(encoding="utf-8"))
    request_id = os.environ.get("MANUAL_EMERGENCY_REQUEST_ID", "").strip()\n    if not request_id:\n        raise ValueError("request_id is required")\n    updated = apply_manual_emergency(schedule, action, requested_at, request_id)

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=".", delete=False) as tmp:
        tmp.write(json.dumps(updated, ensure_ascii=False, separators=(",", ":")) + "\n")
        temp_name = tmp.name
    os.replace(temp_name, PATH)

    # Keep the emergency control in the trusted backup as well, so it survives
    # a later structural recovery of schedule.json.
    backup_path = Path("schedule-backup.json")
    if backup_path.is_file():
        try:
            backup = json.loads(backup_path.read_text(encoding="utf-8"))
            if isinstance(backup, dict):
                backup["emergencyStatus"] = updated["emergencyStatus"]
                with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=".", delete=False) as tmp:
                    tmp.write(json.dumps(backup, ensure_ascii=False, separators=(",", ":")) + "\n")
                    backup_temp = tmp.name
                os.replace(backup_temp, backup_path)
        except (OSError, json.JSONDecodeError):
            print("Warning: trusted backup emergency metadata could not be updated.")

    print(
        "Applied manual emergency command: "
        + ("active" if action == "activate" else "inactive")
        + " at "
        + requested_at.isoformat()
    )


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Cannot apply manual emergency command: {error}", file=sys.stderr)
        raise SystemExit(1)
