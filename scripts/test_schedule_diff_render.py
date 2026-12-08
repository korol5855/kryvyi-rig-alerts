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
    def test_shifted_outage_shows_full_old_and_full_new_intervals(self):
        items = build_diff_items(entry([(600, 780)]), entry([(540, 1020)]))
        self.assertEqual(
            [(item["text"], item["strike"], item["color"]) for item in items],
            [("09:00–17:00", False, "#55dcff"), ("10:00–13:00", True, "#ff6b6b")],
        )

    def test_extended_outage_shows_full_old_and_new_intervals(self):
        items = build_diff_items(entry([(1140, 1350)]), entry([(1140, 1440)]))
        self.assertEqual(
            [(item["text"], item["strike"], item["color"]) for item in items],
            [("19:00–22:30", True, "#ff6b6b"), ("19:00–24:00", False, "#55dcff")],
        )

    def test_unchanged_outage_stays_white_alongside_changed_intervals(self):
        items = build_diff_items(entry([(480, 600), (900, 1020)]), entry([(480, 600), (900, 1080)]))
        self.assertEqual(
            [(item["text"], item["color"], item["strike"]) for item in items],
            [("08:00–10:00", "#fff0f0", False), ("15:00–17:00", "#ff6b6b", True), ("15:00–18:00", "#55dcff", False)],
        )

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
        old = {"date": "2026-12-08", "status": "UnknownStatus", "slots": []}
        new = entry([(480, 540)])
        self.assertIsNone(build_diff_items(old, new))

    def test_partial_forecast_compares_known_outage_intervals(self):
        old = entry([(480, 540)])
        new = entry([(540, 600)])
        old["status"] = "WaitingForSchedule"
        new["status"] = "WaitingForSchedule"
        items = build_diff_items(old, new)
        self.assertEqual([(item["text"], item["strike"]) for item in items], [("08:00–09:00", True), ("09:00–10:00", False)])

    def test_new_forecast_is_white_baseline_not_a_change(self):
        old = {"date": "2026-12-09", "status": "WaitingForSchedule", "slots": []}
        forecast = entry([(480, 600)])
        forecast["date"] = "2026-12-09"
        forecast["forecast"] = True
        self.assertIsNone(build_diff_items(old, forecast))

    def test_first_published_schedule_without_forecast_flag_is_white_baseline(self):
        old = {"date": "2026-12-09", "status": "WaitingForSchedule", "slots": []}
        published = entry([(0, 90), (420, 810), (960, 1350)])
        published["date"] = "2026-12-09"
        self.assertIsNone(build_diff_items(old, published))

    def test_same_schedule_has_no_diff(self):
        self.assertIsNone(build_diff_items(entry([(480, 540)]), entry([(480, 540)])))


if __name__ == "__main__":
    unittest.main()
