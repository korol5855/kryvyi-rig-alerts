#!/usr/bin/env python3
import unittest
from schedule_diff import build_diff_items


def entry(outages):
    slots = []
    cursor = 0
    for start, end in outages:
        if cursor < start:
            slots.append({"start": cursor, "end": start, "type": "NotPlanned"})
        slots.append({"start": start, "end": end, "type": "Definite"})
        cursor = end
    if cursor < 1440:
        slots.append({"start": cursor, "end": 1440, "type": "NotPlanned"})
    return {"date": "2026-12-08", "status": "ScheduleApplies", "slots": slots}


class VisualScheduleDiffTests(unittest.TestCase):
    def test_shifted_outage_marks_old_red_and_new_cyan(self):
        items = build_diff_items(entry([(480, 540)]), entry([(540, 600)]))
        self.assertEqual(
            [(item["text"], item["strike"]) for item in items if item["strike"] or item["color"] == "#55dcff"],
            [("08:00–09:00", True), ("09:00–10:00", False)],
        )

    def test_unchanged_outage_segment_stays_white(self):
        items = build_diff_items(entry([(480, 600)]), entry([(480, 630)]))
        self.assertEqual(items[0]["text"], "08:00–10:00")
        self.assertEqual(items[0]["color"], "#fff0f0")
        self.assertEqual(items[1]["text"], "10:00–10:30")
        self.assertEqual(items[1]["color"], "#55dcff")

    def test_removed_outage_is_struck_through(self):
        items = build_diff_items(entry([(480, 540)]), entry([]))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["text"], "08:00–09:00")
        self.assertTrue(items[0]["strike"])

    def test_no_outages_status_is_treated_as_powered_all_day(self):
        old = entry([(480, 540)])
        new = {"date": old["date"], "status": "NoOutages", "slots": []}
        items = build_diff_items(old, new)
        self.assertEqual(items[0]["text"], "08:00–09:00")
        self.assertTrue(items[0]["strike"])

    def test_unknown_status_does_not_create_false_changes(self):
        old = {"date": "2026-12-08", "status": "WaitingForSchedule", "slots": []}
        new = entry([(480, 540)])
        self.assertIsNone(build_diff_items(old, new))

    def test_partial_forecast_compares_only_known_half_hours(self):
        old = {"date": "2026-12-08", "status": "WaitingForSchedule", "slots": [
            {"start": 480, "end": 540, "type": "Definite"}
        ]}
        new = {"date": "2026-12-08", "status": "WaitingForSchedule", "slots": [
            {"start": 540, "end": 600, "type": "Definite"}
        ]}
        items = build_diff_items(old, new)
        self.assertEqual([(item["text"], item["strike"]) for item in items], [
            ("08:00–09:00", True), ("09:00–10:00", False)
        ])

    def test_same_schedule_has_no_diff(self):
        self.assertIsNone(build_diff_items(entry([(480, 540)]), entry([(480, 540)])))


if __name__ == "__main__":
    unittest.main()
