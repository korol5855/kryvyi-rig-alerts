#!/usr/bin/env python3
import tempfile
import unittest
from unittest.mock import patch

import schedule_to_png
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


def full_schedule(first_entry=None):
    return {
        f"{number}.1": {"today": first_entry or make_entry([(60, 120)])}
        for number in range(1, 19)
    }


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
        self.assertEqual(layout["card_h"], 185 + 8 * 64)

    def test_longest_group_controls_uniform_card_height(self):
        short = make_entry([(60, 120)])
        long = make_entry([(i * 150, i * 150 + 60) for i in range(7)])
        prepared = prepare_groups({"1.1": {"today": short}, "2.1": {"today": long}}, {}, "today")
        layout = calculate_layout(prepared)
        self.assertEqual(layout["max_lines"], 7)
        self.assertEqual(layout["card_h"], 185 + 7 * 64)

    def test_ukrainian_date_uses_supplied_date(self):
        self.assertEqual(ukrainian_date("2026-12-07T00:00:00+02:00"), "Понеділок · 7 грудня 2026")
        self.assertEqual(ukrainian_date("2027-01-01T00:00:00+02:00"), "П’ятниця · 1 січня 2027")


    def test_parser_interval_values_are_preserved_without_recalculation(self):
        source = make_entry([(0, 90), (240, 420), (720, 1440)])
        prepared = prepare_groups({"1.1": {"today": source}}, {}, "today")
        self.assertEqual(prepared[0]["off"], ["00:00–01:30", "04:00–07:00", "12:00–24:00"])
        # The renderer intentionally exposes outage intervals only; powered intervals
        # are not rendered as separate rows. The source slot payload must remain intact.
        self.assertEqual(source["slots"], make_entry([(0, 90), (240, 420), (720, 1440)])["slots"])

    def test_old_and_new_diff_intervals_keep_original_values_and_marks(self):
        old = make_entry([(600, 780)])
        new = make_entry([(540, 1020)])
        prepared = prepare_groups(
            {"1.1": {"today": new}},
            {"1.1": {"today": old}},
            "today",
        )
        self.assertEqual(
            [(v["text"], v["color"], v["strike"]) for v in prepared[0]["diff"]],
            [
                ("09:00–17:00", "#55dcff", False),
                ("10:00–13:00", "#ff6b6b", True),
            ],
        )

    def test_unchanged_intervals_remain_white_with_changed_intervals(self):
        old = make_entry([(480, 600), (900, 1020)])
        new = make_entry([(480, 600), (900, 1080)])
        prepared = prepare_groups(
            {"1.1": {"today": new}},
            {"1.1": {"today": old}},
            "today",
        )
        self.assertEqual(
            [(v["text"], v["color"], v["strike"]) for v in prepared[0]["diff"]],
            [
                ("08:00–10:00", "#fff0f0", False),
                ("15:00–17:00", "#ff6b6b", True),
                ("15:00–18:00", "#55dcff", False),
            ],
        )

    def test_status_fallbacks_are_not_reclassified(self):
        statuses = {
            "NoOutages": "Немає відключень",
            "EmergencyShutdowns": "Екстрені відключення",
            "WaitingForSchedule": "Графік ще не опубліковано",
        }
        for status, expected in statuses.items():
            with self.subTest(status=status):
                schedule = {"1.1": {"today": {
                    "date": "2026-12-07T00:00:00+02:00",
                    "status": status,
                    "slots": [],
                }}}
                prepared = prepare_groups(schedule, {}, "today")
                self.assertEqual(prepared[0]["off"], [expected])

    def test_end_of_day_interval_is_kept(self):
        source = make_entry([(1410, 1440)])
        prepared = prepare_groups({"1.1": {"today": source}}, {}, "today")
        self.assertEqual(prepared[0]["off"], ["23:30–24:00"])

    def test_missing_template_fails_instead_of_silent_publish(self):
        with patch.object(schedule_to_png, "TEMPLATE_PATH", Path("/definitely/missing/schedule-template.png")):
            with self.assertRaises(FileNotFoundError):
                render_schedule(full_schedule(), {}, "today")

    def test_original_template_pixels_outside_schedule_area_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            template_path = Path(tmp) / "template.png"
            output_path = Path(tmp) / "schedule.png"
            original = Image.new("RGBA", (2400, 3200), (17, 39, 61, 255))
            original.save(template_path)
            with patch.object(schedule_to_png, "TEMPLATE_PATH", template_path):
                render_schedule(
                    full_schedule(), {}, "today",
                    output_path=output_path,
                )
            with Image.open(output_path) as rendered:
                self.assertEqual(rendered.getpixel((10, 10)), (17, 39, 61))
                self.assertEqual(rendered.getpixel((2390, 10)), (17, 39, 61))

    def test_template_group_label_area_is_not_overdrawn(self):
        with tempfile.TemporaryDirectory() as tmp:
            template_path = Path(tmp) / "template.png"
            output_path = Path(tmp) / "schedule.png"
            original = Image.new("RGBA", (1512, 2688), (17, 39, 61, 255))
            original.save(template_path)
            with patch.object(schedule_to_png, "TEMPLATE_PATH", template_path):
                render_schedule(
                    full_schedule(), {}, "today",
                    output_path=output_path,
                )
            with Image.open(output_path) as rendered:
                # The left badge area is reserved for the group number printed
                # in the template; only the right-hand time column is overlaid.
                self.assertEqual(rendered.getpixel((64, 472)), (17, 39, 61))
                date_pixels = [
                    rendered.getpixel((px, py))
                    for px in range(200, 760)
                    for py in range(380, 465)
                ]
                self.assertTrue(any(pixel != (17, 39, 61) for pixel in date_pixels))

    def test_png_requires_and_renders_all_eighteen_groups(self):
        schedule = full_schedule(make_entry([(i * 150, i * 150 + 60) for i in range(8)]))
        schedule["2.1"]["today"] = {"date": "2026-12-07T00:00:00+02:00", "status": "NoOutages", "slots": []}
        with tempfile.TemporaryDirectory() as tmp:
            logo_path = Path(tmp) / "logo.png"
            output_path = Path(tmp) / "schedule.png"
            Image.new("RGBA", (120, 120), (20, 120, 180, 255)).save(logo_path)
            size = render_schedule(schedule, {}, "today", logo_path, output_path)
            self.assertTrue(output_path.is_file())
            self.assertGreater(output_path.stat().st_size, 1000)
            self.assertLessEqual(sum(size), 9900)

    def test_partial_group_set_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "incomplete 18-group"):
            render_schedule({"1.1": {"today": make_entry([(60, 120)])}}, {}, "today")


if __name__ == "__main__":
    unittest.main()
