#!/usr/bin/env python3
"""Regression tests for delayed daily greeting workflow runs."""
from datetime import datetime
import unittest
from zoneinfo import ZoneInfo

from send_push_reminders import _delivery_succeeded, _greeting_event_for_time, _no_outages_notifications

TZ = ZoneInfo("Europe/Kyiv")


class DailyGreetingWindowTests(unittest.TestCase):
    def test_delivery_response_requires_zero_failures(self):
        self.assertTrue(_delivery_succeeded('{"sent": 3, "failed": 0}'))
        self.assertFalse(_delivery_succeeded('{"sent": 2, "failed": 1}'))
        self.assertFalse(_delivery_succeeded('{"sent": 0, "failed": 0} trailing'))
        self.assertFalse(_delivery_succeeded('{"sent": 1}'))

    def test_morning_greeting_at_scheduled_time(self):
        self.assertEqual(_greeting_event_for_time(datetime(2026, 12, 23, 6, 0, tzinfo=TZ)), "morning")

    def test_morning_greeting_catches_up_after_delayed_run(self):
        self.assertEqual(_greeting_event_for_time(datetime(2026, 12, 23, 6, 15, tzinfo=TZ)), "morning")

    def test_morning_greeting_does_not_send_early_or_too_late(self):
        self.assertIsNone(_greeting_event_for_time(datetime(2026, 12, 23, 5, 59, tzinfo=TZ)))
        self.assertIsNone(_greeting_event_for_time(datetime(2026, 12, 23, 6, 16, tzinfo=TZ)))

    def test_night_greeting_catches_up_after_delayed_run(self):
        self.assertEqual(_greeting_event_for_time(datetime(2026, 12, 23, 22, 10, tzinfo=TZ)), "night")

    def test_night_greeting_does_not_overlap_next_day(self):
        self.assertIsNone(_greeting_event_for_time(datetime(2026, 12, 24, 0, 1, tzinfo=TZ)))

    def test_no_outages_notice_only_after_last_outage_and_when_power_is_on(self):
        from detect_schedule_changes import GROUPS
        now = datetime.now(TZ).replace(hour=13, minute=17, second=0, microsecond=0)
        date_text = now.date().isoformat()
        schedule = {}
        for group in GROUPS:
            schedule[group] = {"today": {
                "date": date_text,
                "status": "ScheduleApplies",
                "slots": [{"start": 0, "end": 1440, "type": "NotPlanned"}],
            }}
        schedule["1.1"]["today"]["slots"] = [
            {"start": 0, "end": 300, "type": "NotPlanned"},
            {"start": 300, "end": 600, "type": "Definite"},
            {"start": 600, "end": 1440, "type": "NotPlanned"},
        ]
        schedule["2.1"]["today"]["slots"] = [
            {"start": 0, "end": 1440, "type": "Definite"},
        ]
        schedule["3.1"]["today"]["slots"] = [
            {"start": 0, "end": 900, "type": "NotPlanned"},
            {"start": 900, "end": 1200, "type": "Definite"},
            {"start": 1200, "end": 1440, "type": "NotPlanned"},
        ]
        result = _no_outages_notifications(schedule, now)
        groups = {item["groups"][0] for item in result}
        self.assertIn("1.1", groups)
        self.assertNotIn("2.1", groups)
        self.assertNotIn("3.1", groups)
        self.assertEqual(len(result), 16)
        self.assertTrue(all(item["kind"] == "no_outages_today" for item in result))

    def test_no_outages_notice_requires_all_18_groups_published(self):
        now = datetime.now(TZ).replace(hour=13, minute=17, second=0, microsecond=0)
        date_text = now.date().isoformat()
        schedule = {
            f"{number}.1": {"today": {
                "date": date_text,
                "status": "ScheduleApplies",
                "slots": [{"start": 0, "end": 1440, "type": "NotPlanned"}],
            }}
            for number in range(1, 18)
        }
        self.assertEqual(_no_outages_notifications(schedule, now), [])


if __name__ == "__main__":
    unittest.main()
