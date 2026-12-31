#!/usr/bin/env python3
"""Regression tests for calendar-date normalization of the public schedule."""
import unittest
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sanitize_schedule_dates import GROUPS, normalize_schedule

TZ = ZoneInfo("Europe/Kyiv")
TODAY = date(2026, 12, 31)


def entry(day, status="ScheduleApplies"):
    return {
        "date": datetime.combine(day, time.min, TZ).isoformat(),
        "status": status,
        "slots": [{"start": 0, "end": 1440, "type": "NotPlanned"}]
        if status == "ScheduleApplies" else [],
    }


def schedule(today=TODAY, tomorrow=TODAY + timedelta(days=1)):
    return {
        group: {
            "today": entry(today),
            "tomorrow": entry(tomorrow),
            "updatedOn": "2026-12-30T22:00:00+00:00",
        }
        for group in GROUPS
    }


class ScheduleDateSanitizerTests(unittest.TestCase):
    def test_stale_tomorrow_is_cleared_instead_of_left_as_yesterday(self):
        data = schedule(tomorrow=date(2026, 12, 30))
        normalized, changes = normalize_schedule(data, TODAY)
        self.assertEqual(len(changes), len(GROUPS))
        for group in GROUPS:
            value = normalized[group]["tomorrow"]
            self.assertEqual(value["date"][:10], "2027-01-01")
            self.assertEqual(value["status"], "WaitingForSchedule")
            self.assertEqual(value["slots"], [])
            self.assertEqual(normalized[group]["today"]["date"][:10], "2026-12-31")

    def test_rollover_promotes_previous_tomorrow_to_today(self):
        previous_tomorrow = date(2026, 12, 31)
        data = schedule(today=date(2026, 12, 30), tomorrow=previous_tomorrow)
        normalized, changes = normalize_schedule(data, TODAY)
        self.assertEqual(len(changes), 2 * len(GROUPS))
        for group in GROUPS:
            self.assertEqual(normalized[group]["today"]["date"][:10], "2026-12-31")
            self.assertEqual(normalized[group]["today"]["status"], "ScheduleApplies")
            self.assertEqual(normalized[group]["tomorrow"]["date"][:10], "2027-01-01")
            self.assertEqual(normalized[group]["tomorrow"]["status"], "WaitingForSchedule")

    def test_already_current_schedule_is_unchanged(self):
        data = schedule()
        normalized, changes = normalize_schedule(data, TODAY)
        self.assertIs(normalized, data)
        self.assertEqual(changes, [])

    def test_missing_entries_are_created_as_waiting(self):
        data = schedule()
        for group in GROUPS:
            data[group].pop("tomorrow")
        normalized, changes = normalize_schedule(data, TODAY)
        self.assertEqual(len(changes), len(GROUPS))
        for group in GROUPS:
            self.assertEqual(normalized[group]["tomorrow"]["status"], "WaitingForSchedule")
            self.assertEqual(normalized[group]["tomorrow"]["date"][:10], "2027-01-01")


if __name__ == "__main__":
    unittest.main()
