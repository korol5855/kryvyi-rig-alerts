#!/usr/bin/env python3
import unittest
import tempfile
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from detect_schedule_changes import (GROUPS, day_is_fully_published, marker_matches,
                                     publication_plan, publication_date, semantic_hash)
from remove_weekly_forecast import strip_forecasts
from write_publication_marker import write_marker

TZ = ZoneInfo("Europe/Kyiv")


def published_entry(date, outage_start=120, outage_end=240):
    return {
        "date": date,
        "status": "ScheduleApplies",
        "slots": [
            {"start": 0, "end": outage_start, "type": "NotPlanned"},
            {"start": outage_start, "end": outage_end, "type": "Definite"},
            {"start": outage_end, "end": 1440, "type": "NotPlanned"},
        ],
    }


def schedule(today=None):
    today = today or datetime.now(TZ).date()
    return {
        group: {
            "today": published_entry(today.isoformat()),
            "tomorrow": published_entry((today + timedelta(days=1)).isoformat(), 300, 420),
        }
        for group in GROUPS
    }


class IndependentTelegramPublicationTests(unittest.TestCase):
    def test_both_days_are_queued_in_the_same_run(self):
        data = schedule()
        changed, _ = publication_plan(data, {})
        self.assertEqual(changed, {"today": True, "tomorrow": True})

    def test_success_markers_suppress_repeated_posts(self):
        data = schedule()
        markers = {
            day: json.dumps({
                "day": day,
                "date": publication_date(data, day),
                "sha256": semantic_hash(data, day),
            })
            for day in ("today", "tomorrow")
        }
        changed, _ = publication_plan(data, markers)
        self.assertEqual(changed, {"today": False, "tomorrow": False})

    def test_tomorrow_post_suppresses_same_schedule_after_midnight_rollover(self):
        today = datetime.now(TZ).date()
        yesterday_schedule = schedule(today - timedelta(days=1))
        current_schedule = schedule(today)
        for group in GROUPS:
            # The schedule that was "tomorrow" before midnight becomes "today".
            current_schedule[group]["today"] = dict(yesterday_schedule[group]["tomorrow"])
        tomorrow_marker = json.dumps({
            "day": "tomorrow",
            "date": publication_date(yesterday_schedule, "tomorrow"),
            "sha256": semantic_hash(yesterday_schedule, "tomorrow"),
        })
        changed, _ = publication_plan(current_schedule, {"tomorrow": tomorrow_marker})
        self.assertFalse(changed["today"])
        self.assertTrue(changed["tomorrow"])

    def test_real_change_after_midnight_still_publishes(self):
        today = datetime.now(TZ).date()
        yesterday_schedule = schedule(today - timedelta(days=1))
        current_schedule = schedule(today)
        for group in GROUPS:
            current_schedule[group]["today"] = dict(yesterday_schedule[group]["tomorrow"])
        tomorrow_marker = json.dumps({
            "day": "tomorrow",
            "date": publication_date(yesterday_schedule, "tomorrow"),
            "sha256": semantic_hash(yesterday_schedule, "tomorrow"),
        })
        current_schedule["5.1"]["today"]["slots"][1]["end"] = 450
        current_schedule["5.1"]["today"]["slots"][2]["start"] = 450
        changed, _ = publication_plan(current_schedule, {"tomorrow": tomorrow_marker})
        self.assertTrue(changed["today"])

    def test_real_hour_change_is_published_again(self):
        data = schedule()
        marker = json.dumps({
            "day": "today",
            "date": publication_date(data, "today"),
            "sha256": semantic_hash(data, "today"),
        })
        data["5.1"]["today"]["slots"][1]["end"] = 270
        data["5.1"]["today"]["slots"][2]["start"] = 270
        self.assertFalse(marker_matches(marker, "today", publication_date(data, "today"), semantic_hash(data, "today")))
        changed, _ = publication_plan(data, {"today": marker})
        self.assertTrue(changed["today"])

    def test_marker_for_today_never_suppresses_tomorrow(self):
        data = schedule()
        today_marker = json.dumps({
            "day": "today",
            "date": publication_date(data, "today"),
            "sha256": semantic_hash(data, "today"),
        })
        self.assertFalse(marker_matches(today_marker, "tomorrow", publication_date(data, "tomorrow"), semantic_hash(data, "tomorrow")))

    def test_stale_todays_date_cannot_be_published_as_tomorrow(self):
        data = schedule()
        for group in GROUPS:
            data[group]["tomorrow"]["date"] = datetime.now(TZ).date().isoformat()
        self.assertFalse(day_is_fully_published(data, "tomorrow"))
        changed, _ = publication_plan(data, {})
        self.assertFalse(changed["tomorrow"])

    def test_incomplete_tomorrow_does_not_publish_or_repeat(self):
        data = schedule()
        for group in GROUPS:
            data[group]["tomorrow"] = {
                "date": (datetime.now(TZ).date() + timedelta(days=1)).isoformat(), "status": "WaitingForSchedule", "slots": []
            }
        changed, _ = publication_plan(data, {})
        self.assertFalse(changed["tomorrow"])

    def test_today_and_tomorrow_markers_are_independent(self):
        data = schedule()
        markers = {"today": semantic_hash(data, "today"), "tomorrow": ""}
        changed, _ = publication_plan(data, markers)
        self.assertEqual(changed, {"today": False, "tomorrow": True})

    def test_incomplete_group_set_is_never_published(self):
        data = schedule()
        del data["18.1"]
        self.assertFalse(day_is_fully_published(data, "today"))

    def test_partial_day_coverage_is_never_published(self):
        data = schedule()
        data["4.1"]["tomorrow"]["slots"] = [
            {"start": 0, "end": 300, "type": "NotPlanned"},
            {"start": 300, "end": 420, "type": "Definite"},
        ]
        self.assertFalse(day_is_fully_published(data, "tomorrow"))

    def test_no_outages_is_a_confirmed_full_day(self):
        data = schedule()
        for group in GROUPS:
            data[group]["tomorrow"] = {
                "date": (datetime.now(TZ).date() + timedelta(days=1)).isoformat(), "status": "NoOutages", "slots": []
            }
        self.assertTrue(day_is_fully_published(data, "tomorrow"))

    def test_success_marker_is_written_only_for_a_complete_day(self):
        data = schedule()
        with tempfile.TemporaryDirectory() as tmp:
            path = write_marker("today", data, Path(tmp))
            marker = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(marker["day"], "today")
            self.assertEqual(marker["date"], publication_date(data, "today"))
            self.assertEqual(marker["sha256"], semantic_hash(data, "today"))
            with self.assertRaises(ValueError):
                write_marker("tomorrow", {"1.1": data["1.1"]}, Path(tmp))

    def test_weekly_forecast_is_demoted_to_unpublished(self):
        data = {"1.1": {"tomorrow": {
            "date": "2026-12-09", "status": "ScheduleApplies",
            "source": "yasno-probable", "forecast": True,
            "slots": [{"start": 0, "end": 1440, "type": "NotPlanned"}],
        }}}
        self.assertEqual(strip_forecasts(data), 1)
        entry = data["1.1"]["tomorrow"]
        self.assertEqual(entry["status"], "WaitingForSchedule")
        self.assertEqual(entry["slots"], [])
        self.assertNotIn("forecast", entry)
        self.assertNotIn("source", entry)


if __name__ == "__main__":
    unittest.main()
