#!/usr/bin/env python3
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from schedule_to_png import calculate_layout, prepare_groups, render_schedule, ukrainian_date


def make_entry(outages, date="2026-12-07T00:00:00+02:00"):
    slots = []
    cursor = 0
    for start, end in outages:
        if cursor < start:
            slots.append({"start": cursor, "end": start, "type": "NotPlanned"})
        slots.append({"start": start, "end": end, "type": "Definite"})
        cursor = end
    if cursor < 1440:
        slots.append({"start": cursor, "end": 1440, "type": "NotPlanned"})
    return {"date": date, "status": "ScheduleApplies", "slots": slots}


class SchedulePngRendererTests(unittest.TestCase):
    def test_dynamic_group_count_and_natural_sort(self):
        schedule = {
            "10.1": {"today": make_entry([(60, 120)])},
            "2.1": {"today": make_entry([(120, 180)])},
            "1.2": {"today": make_entry([(180, 240)])},
        }
        prepared = prepare_groups(schedule, {}, "today")
        self.assertEqual([item["key"] for item in prepared], ["1.2", "2.1", "10.1"])
        self.assertEqual(len(prepared), 3)

    def test_eight_intervals_are_all_kept_and_expand_cards(self):
        outages = [(i * 150, i * 150 + 60) for i in range(8)]
        schedule = {"1.1": {"today": make_entry(outages)}}
        prepared = prepare_groups(schedule, {}, "today")
        self.assertEqual(len(prepared[0]["off"]), 8)
        layout = calculate_layout(prepared)
        self.assertEqual(layout["max_lines"], 8)
        self.assertGreater(layout["card_h"], 4 * 104 + 300)

    def test_longest_group_controls_uniform_card_height(self):
        short = make_entry([(60, 120)])
        long = make_entry([(i * 150, i * 150 + 60) for i in range(7)])
        prepared = prepare_groups({"1.1": {"today": short}, "2.1": {"today": long}}, {}, "today")
        layout = calculate_layout(prepared)
        self.assertEqual(layout["max_lines"], 7)
        self.assertEqual(layout["card_h"], 300 + 7 * 104)

    def test_ukrainian_date_uses_supplied_date(self):
        self.assertEqual(ukrainian_date("2026-12-07T00:00:00+02:00"), "Понеділок, 7 грудня 2026")
        self.assertEqual(ukrainian_date("2027-01-01T00:00:00+02:00"), "П’ятниця, 1 січня 2027")

    def test_missing_logo_fails_instead_of_silent_publish(self):
        with self.assertRaises(FileNotFoundError):
            render_schedule({"1.1": {"today": make_entry([(60, 120)])}}, {}, "today",
                            logo_path="/definitely/missing/original-logo.png")

    def test_png_renders_with_dynamic_group_count(self):
        schedule = {
            "1.1": {"today": make_entry([(i * 150, i * 150 + 60) for i in range(8)])},
            "2.1": {"today": {"date": "2026-12-07T00:00:00+02:00", "status": "NoOutages", "slots": []}},
        }
        with tempfile.TemporaryDirectory() as tmp:
            logo_path = Path(tmp) / "logo.png"
            output_path = Path(tmp) / "schedule.png"
            Image.new("RGBA", (120, 120), (20, 120, 180, 255)).save(logo_path)
            size = render_schedule(schedule, {}, "today", logo_path, output_path)
            self.assertTrue(output_path.is_file())
            self.assertGreater(output_path.stat().st_size, 1000)
            self.assertLessEqual(sum(size), 9900)


if __name__ == "__main__":
    unittest.main()
