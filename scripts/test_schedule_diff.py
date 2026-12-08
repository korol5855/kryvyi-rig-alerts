#!/usr/bin/env python3
"""Regression tests for semantic half-hour schedule comparison."""
import unittest
from detect_schedule_changes import day_changed, day_states, semantic_hash


def entry(status="ScheduleApplies", source="yasno"):
    return {
        "date": "2026-12-08",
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
        before = {"date": "2026-12-08", "status": "WaitingForSchedule", "slots": []}
        after = entry(status="WaitingForSchedule")
        self.assertTrue(day_changed(before, after))

    def test_loss_of_known_data_does_not_publish_an_empty_schedule(self):
        before = entry(status="ScheduleApplies")
        after = {"date": "2026-12-08", "status": "ScheduleApplies", "slots": []}
        self.assertFalse(day_changed(before, after))

    def test_publication_status_transition_is_detected(self):
        before = {"date": "2026-12-08", "status": "WaitingForSchedule", "slots": []}
        after = entry(status="ScheduleApplies")
        self.assertTrue(day_changed(before, after))

    def test_no_outages_means_powered_all_day(self):
        self.assertEqual(set(day_states({"status": "NoOutages"})), {"on"})

    def test_semantic_hash_ignores_source_metadata(self):
        first = {"1.1": {"tomorrow": entry(source="one")}}
        second = {"1.1": {"tomorrow": entry(source="two")}}
        self.assertEqual(semantic_hash(first, "tomorrow"), semantic_hash(second, "tomorrow"))


if __name__ == "__main__":
    unittest.main()
