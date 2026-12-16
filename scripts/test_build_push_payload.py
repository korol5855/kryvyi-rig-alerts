#!/usr/bin/env python3
"""Regression tests for group-targeted push notification payloads."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from build_push_payload import build_payload
from detect_schedule_changes import GROUPS


TZ = ZoneInfo("Europe/Kyiv")


def entry(day, kind):
    return {
        "date": day,
        "status": "ScheduleApplies",
        "slots": [{"start": 0, "end": 1440, "type": kind}]
    }


class BuildPushPayloadTests(unittest.TestCase):
    def test_only_groups_with_real_changes_are_included(self):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        old = {}
        new = {}
        for group in GROUPS:
            old[group] = {
                "today": entry(today.isoformat(), "NotPlanned"),
                "tomorrow": entry(tomorrow.isoformat(), "NotPlanned")
            }
            new[group] = {
                "today": entry(today.isoformat(), "Definite" if group == "1.1" else "NotPlanned"),
                "tomorrow": entry(tomorrow.isoformat(), "NotPlanned")
            }

        payload = build_payload(old, new)
        self.assertEqual(len(payload["changes"]), 1)
        self.assertEqual(payload["changes"][0]["day"], "today")
        self.assertEqual(payload["changes"][0]["groups"], ["1.1"])
        self.assertEqual(len(payload["changes"][0]["hash"]), 64)

    def test_unchanged_schedule_does_not_create_notifications(self):
        today = datetime.now(TZ).date()
        tomorrow = today + timedelta(days=1)
        schedule = {
            group: {
                "today": entry(today.isoformat(), "NotPlanned"),
                "tomorrow": entry(tomorrow.isoformat(), "NotPlanned")
            }
            for group in GROUPS
        }
        self.assertEqual(build_payload(schedule, schedule), {"changes": []})

    def test_midnight_rollover_does_not_repeat_tomorrows_same_hours(self):
        today = datetime.now(TZ).date()
        yesterday = today - timedelta(days=1)
        tomorrow = today + timedelta(days=1)
        old = {
            group: {
                "today": entry(yesterday.isoformat(), "NotPlanned"),
                "tomorrow": entry(today.isoformat(), "Definite")
            }
            for group in GROUPS
        }
        new = {
            group: {
                "today": entry(today.isoformat(), "Definite"),
                "tomorrow": {
                    "date": tomorrow.isoformat(),
                    "status": "WaitingForSchedule",
                    "slots": []
                }
            }
            for group in GROUPS
        }
        self.assertEqual(build_payload(old, new), {"changes": []})


if __name__ == "__main__":
    unittest.main()
