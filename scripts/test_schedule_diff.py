#!/usr/bin/env python3
"""Regression tests for semantic half-hour schedule comparison."""
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Kyiv")
from detect_schedule_changes import day_changed, day_states, semantic_hash, tomorrow_is_fully_published


def entry(status="ScheduleApplies", source="yasno", date_value=None):
    return {
        "date": date_value or datetime.now(TZ).date().isoformat(),
        "status": status,
        "source": source,
        "slots": [
            {"start": 0, "end": 720, "type": "NotPlanned"},
            {"start": 720, "end": 1440, "type": "Definite"},
        ],
    }


class ScheduleDiffTests(unittest.TestCase):
    def test_source_metadata_does_not_count_as_change(self):
        self.assertFalse(day_changed(entry(source="old"), entry(source="new")))

    def test_half_hour_state_change_is_detected(self):
        before = entry()
        after = entry()
        after["slots"][0]["end"] = 690
        after["slots"][1]["start"] = 690
        after["slots"][1]["type"] = "NotPlanned"
        self.assertTrue(day_changed(before, after))

    def test_newly_published_known_intervals_are_detected(self):
        before = {"date": (datetime.now(TZ).date() + timedelta(days=1)).isoformat(), "status": "WaitingForSchedule", "slots": []}
        after = entry(status="WaitingForSchedule")
        self.assertTrue(day_changed(before, after))

    def test_unknown_intervals_are_not_reported_as_changes(self):
        before = entry(status="ScheduleApplies")
        after = {"date": (datetime.now(TZ).date().isoformat()), "status": "ScheduleApplies", "slots": []}
        self.assertFalse(day_changed(before, after))

    def test_publication_status_transition_is_detected(self):
        before = {"date": (datetime.now(TZ).date().isoformat()), "status": "WaitingForSchedule", "slots": []}
        after = entry(status="ScheduleApplies")
        self.assertTrue(day_changed(before, after))

    def test_no_outages_means_powered_all_day(self):
        self.assertEqual(set(day_states({"status": "NoOutages"})), {"on"})

    def test_semantic_hash_ignores_source_metadata(self):
        first = {"1.1": {"tomorrow": entry(source="one")}}
        second = {"1.1": {"tomorrow": entry(source="two")}}
        self.assertEqual(semantic_hash(first, "tomorrow"), semantic_hash(second, "tomorrow"))

    def test_tomorrow_requires_all_18_groups_to_be_published(self):
        schedule = {
            group: {"tomorrow": entry(date_value=(datetime.now(TZ).date() + timedelta(days=1)).isoformat())}
            for group in [f"{number}.1" for number in range(1, 19)]
        }
        self.assertTrue(tomorrow_is_fully_published(schedule))
        schedule["18.1"]["tomorrow"] = {
            "date": (datetime.now(TZ).date().isoformat()), "status": "WaitingForSchedule", "slots": []
        }
        self.assertFalse(tomorrow_is_fully_published(schedule))

    def test_no_outages_counts_as_a_published_group(self):
        schedule = {
            group: {"tomorrow": entry(date_value=(datetime.now(TZ).date() + timedelta(days=1)).isoformat())}
            for group in [f"{number}.1" for number in range(1, 19)]
        }
        schedule["18.1"]["tomorrow"] = {
            "date": (datetime.now(TZ).date() + timedelta(days=1)).isoformat(), "status": "NoOutages", "slots": []
        }
        self.assertTrue(tomorrow_is_fully_published(schedule))

    def test_missing_group_prevents_tomorrow_publication(self):
        schedule = {
            group: {"tomorrow": entry()}
            for group in [f"{number}.1" for number in range(1, 18)]
        }
        self.assertFalse(tomorrow_is_fully_published(schedule))


if __name__ == "__main__":
    unittest.main()
