#!/usr/bin/env python3
"""Tests for timestamp-aware multi-source schedule selection."""
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from merge_dtek_fallback import GROUPS, day_is_complete, parse_source_time, should_replace_day

TZ = ZoneInfo("Europe/Kyiv")
DATE = "2026-12-08"


def sample_schedule(timestamp="2026-12-07T10:00:00+02:00", status="ScheduleApplies"):
    return {
        group: {
            "updatedOn": timestamp,
            "tomorrow": {
                "date": DATE,
                "status": status,
                "slots": [{"start": 0, "end": 1440, "type": "NotPlanned"}]
                if status == "ScheduleApplies" else [],
            },
        }
        for group in GROUPS
    }


class MultiSourceSelectionTests(unittest.TestCase):
    def test_newer_dtek_replaces_yasno_for_whole_day(self):
        schedule = sample_schedule()
        replace, _ = should_replace_day(schedule, "tomorrow", DATE, "2026-12-07T10:05:00+02:00")
        self.assertTrue(replace)

    def test_older_dtek_does_not_replace_current_dtek(self):
        schedule = sample_schedule()
        for group in GROUPS:
            schedule[group]["tomorrow"]["source"] = "dtek-official"
        replace, _ = should_replace_day(schedule, "tomorrow", DATE, "2026-12-07T09:59:00+02:00")
        self.assertFalse(replace)

    def test_equal_timestamp_does_not_replace_current_dtek(self):
        schedule = sample_schedule()
        for group in GROUPS:
            schedule[group]["tomorrow"]["source"] = "dtek-official"
        replace, _ = should_replace_day(schedule, "tomorrow", DATE, "2026-12-07T10:00:00+02:00")
        self.assertFalse(replace)

    def test_dtek_fills_unpublished_yasno_forecast(self):
        schedule = sample_schedule(status="WaitingForSchedule")
        replace, _ = should_replace_day(schedule, "tomorrow", DATE, "2026-12-07T10:00:00+02:00")
        self.assertTrue(replace)

    def test_emergency_status_is_protected(self):
        schedule = sample_schedule()
        schedule["8.1"]["tomorrow"]["status"] = "EmergencyShutdowns"
        schedule["8.1"]["tomorrow"]["slots"] = []
        replace, _ = should_replace_day(schedule, "tomorrow", DATE, "2026-12-07T11:00:00+02:00")
        self.assertFalse(replace)

    def test_missing_current_dtek_timestamp_does_not_allow_blind_override(self):
        schedule = sample_schedule(timestamp=None)
        for group in GROUPS:
            schedule[group]["tomorrow"]["source"] = "dtek-official"
        replace, _ = should_replace_day(schedule, "tomorrow", DATE, "2026-12-07T11:00:00+02:00")
        self.assertFalse(replace)

    def test_candidate_must_be_newer_than_every_published_dtek_group(self):
        schedule = sample_schedule()
        for group in GROUPS:
            schedule[group]["tomorrow"]["source"] = "dtek-official"
        schedule["18.1"]["updatedOn"] = "2026-12-07T10:06:00+02:00"
        replace, _ = should_replace_day(schedule, "tomorrow", DATE, "2026-12-07T10:05:00+02:00")
        self.assertFalse(replace)


    def test_dtek_primary_replaces_yasno_even_when_yasno_timestamp_is_newer(self):
        schedule = sample_schedule(timestamp="2026-12-07T10:10:00+02:00")
        for group in GROUPS:
            schedule[group]["tomorrow"]["source"] = "yasno"
        replace, reason = should_replace_day(schedule, "tomorrow", DATE, "2026-12-07T10:05:00+02:00")
        self.assertTrue(replace)
        self.assertIn("primary", reason)

    def test_older_dtek_does_not_replace_existing_dtek(self):
        schedule = sample_schedule(timestamp="2026-12-07T10:10:00+02:00")
        for group in GROUPS:
            schedule[group]["tomorrow"]["source"] = "dtek-official"
        replace, _ = should_replace_day(schedule, "tomorrow", DATE, "2026-12-07T10:05:00+02:00")
        self.assertFalse(replace)

    def test_newer_dtek_replaces_existing_dtek(self):
        schedule = sample_schedule(timestamp="2026-12-07T10:00:00+02:00")
        for group in GROUPS:
            schedule[group]["tomorrow"]["source"] = "dtek-official"
        replace, _ = should_replace_day(schedule, "tomorrow", DATE, "2026-12-07T10:05:00+02:00")
        self.assertTrue(replace)

    def test_timestamp_must_have_timezone(self):
        self.assertIsNone(parse_source_time("2026-12-07T10:00:00"))
        self.assertIsNotNone(parse_source_time("2026-12-07T10:00:00+02:00"))

    def test_incomplete_dtek_groups_are_rejected(self):
        class Fake:
            groups = {group: () for group in GROUPS[:-1]}
            unknown = {}
            updated_at = datetime(2026, 12, 7, 10, tzinfo=TZ)
        ok, _ = day_is_complete(Fake())
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
