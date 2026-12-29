#!/usr/bin/env python3
"""Regression tests for delayed daily greeting workflow runs."""
from datetime import datetime
import unittest
from zoneinfo import ZoneInfo

from send_push_reminders import _delivery_succeeded, _greeting_event_for_time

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



if __name__ == "__main__":
    unittest.main()
