#!/usr/bin/env python3
"""Tests for timestamp-aware multi-source schedule selection."""
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from merge_dtek_fallback import (
    GROUPS, day_is_complete, mirror_attention_text, mirror_source_timestamp,
    preferred_curl_browser_target,
    parse_source_time, should_replace_day,
)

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


class CurlBrowserSelectionTests(unittest.TestCase):
    def test_prefers_newest_supported_chrome_profile(self):
        class Browser:
            def __init__(self, value):
                self.value = value
        self.assertEqual(
            preferred_curl_browser_target([Browser("chrome120"), Browser("chrome136"), Browser("safari18")]),
            "chrome136",
        )

    def test_uses_known_chrome_fallback_when_no_profile_is_reported(self):
        class Browser:
            def __init__(self, value):
                self.value = value
        self.assertEqual(preferred_curl_browser_target([Browser("safari18")]), "chrome120")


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

    def test_mirror_uses_successful_status_timestamp_when_fact_update_is_null(self):
        payload = {
            "lastUpdated": "2026-12-30T09:11:18.360Z",
            "lastUpdateStatus": {
                "ok": True,
                "code": 200,
                "at": "2026-12-30T09:11:18.360Z",
            },
            "fact": {"update": None},
        }
        timestamp = mirror_source_timestamp(payload)
        self.assertEqual(
            timestamp,
            datetime(2026, 12, 30, 9, 11, 18, 360000, tzinfo=timezone.utc),
        )
        candidate = SimpleNamespace(
            groups={group: () for group in GROUPS},
            unknown={},
            updated_at=timestamp,
            outages=lambda _group: (),
        )
        self.assertTrue(day_is_complete(candidate)[0])

    def test_mirror_rejects_failed_or_unverified_update_status(self):
        self.assertIsNone(mirror_source_timestamp({
            "lastUpdated": "2026-12-30T09:11:18Z",
            "lastUpdateStatus": {"ok": False, "code": 403},
        }))
        self.assertIsNone(mirror_source_timestamp({
            "lastUpdated": "2026-12-30T09:11:18Z",
            "lastUpdateStatus": {"ok": True, "code": 503},
        }))
        self.assertIsNone(mirror_source_timestamp({
            "lastUpdated": "2026-12-30T09:11:18Z",
        }))

    def test_mirror_falls_back_to_last_updated_when_status_time_is_invalid(self):
        self.assertEqual(
            mirror_source_timestamp({
                "lastUpdated": "2026-12-30T09:11:18+00:00",
                "lastUpdateStatus": {"ok": True, "code": 200, "at": "invalid"},
            }),
            datetime.fromisoformat("2026-12-30T09:11:18+00:00"),
        )

    def test_mirror_version_timestamp_is_not_rejected_solely_for_age(self):
        # v0.7.16 checks fact.today rollover for freshness. lastUpdated is a
        # schedule-version time and can be older when the graph has not changed.
        timestamp = mirror_source_timestamp({
            "lastUpdated": "2026-12-29T11:11:18+00:00",
            "lastUpdateStatus": {
                "ok": True,
                "code": 200,
                "at": "2026-12-29T11:11:18+00:00",
            },
        })
        self.assertIsNotNone(timestamp)

    def test_mirror_attention_banner_is_preserved_for_logs(self):
        message = "Повідомлено про аварію або масові відключення. Графік може не діяти."
        self.assertEqual(
            mirror_attention_text({"attention": {"text": message}}),
            message,
        )
        self.assertEqual(
            mirror_attention_text({"attention": message}),
            message,
        )
        self.assertEqual(mirror_attention_text({"attention": None}), "")

    def test_incomplete_dtek_groups_are_rejected(self):
        class Fake:
            groups = {group: () for group in GROUPS[:-1]}
            unknown = {}
            updated_at = datetime(2026, 12, 7, 10, tzinfo=TZ)
        ok, _ = day_is_complete(Fake())
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
