#!/usr/bin/env python3
"""Regression tests for schedule validation."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from validate_schedule import GROUPS, ValidationError, validate

TZ = ZoneInfo("Europe/Kyiv")

def sample_schedule():
    today = datetime.now(TZ).date()
    return {
        group: {
            "today": {
                "date": today.isoformat(), "status": "ScheduleApplies",
                "slots": [
                    {"start": 0, "end": 720, "type": "NotPlanned"},
                    {"start": 720, "end": 1440, "type": "Definite"},
                ],
            },
            "tomorrow": {
                "date": (today + timedelta(days=1)).isoformat(),
                "status": "WaitingForSchedule", "slots": [],
            },
        }
        for group in GROUPS
    }

class ScheduleValidationTests(unittest.TestCase):
    def validate_data(self, data, mode="incoming"):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            return validate(path, mode)

    def test_accepts_complete_schedule(self):
        groups, slots = self.validate_data(sample_schedule())
        self.assertEqual((groups, slots), (18, 36))

    def test_rejects_missing_group(self):
        data = sample_schedule()
        del data["9.1"]
        with self.assertRaises(ValidationError):
            self.validate_data(data)

    def test_rejects_wrong_day(self):
        data = sample_schedule()
        data["1.1"]["today"]["date"] = "2020-01-01"
        with self.assertRaises(ValidationError):
            self.validate_data(data)

    def test_current_mode_rejects_stale_tomorrow_date(self):
        data = sample_schedule()
        data["1.1"]["tomorrow"]["date"] = "2026-12-30"
        with self.assertRaises(ValidationError):
            self.validate_data(data, mode="current")

    def test_current_mode_accepts_waiting_for_tomorrow_on_correct_date(self):
        data = sample_schedule()
        groups, _ = self.validate_data(data, mode="current")
        self.assertEqual(groups, 18)

    def test_rejects_gap_or_overlap(self):
        data = sample_schedule()
        data["2.1"]["today"]["slots"][0]["end"] = 600
        with self.assertRaises(ValidationError):
            self.validate_data(data)

    def test_rejects_unknown_slot_type(self):
        data = sample_schedule()
        data["3.1"]["today"]["slots"][0]["type"] = "Maybe"
        with self.assertRaises(ValidationError):
            self.validate_data(data)

    def test_structural_mode_allows_previous_date(self):
        data = sample_schedule()
        for group in GROUPS:
            data[group]["today"]["date"] = "2026-12-01"
        groups, _ = self.validate_data(data, mode="structural")
        self.assertEqual(groups, 18)

    def test_rejects_mixed_group_dates(self):
        data = sample_schedule()
        data["1.1"]["today"]["date"] = "2026-12-01"
        with self.assertRaises(ValidationError):
            self.validate_data(data, mode="structural")

    def test_rejects_non_half_hour_boundaries(self):
        data = sample_schedule()
        data["4.1"]["today"]["slots"][0]["end"] = 715
        data["4.1"]["today"]["slots"][1]["start"] = 715
        with self.assertRaises(ValidationError):
            self.validate_data(data)

    def test_rejects_outage_slots_with_no_outages_status(self):
        data = sample_schedule()
        data["5.1"]["today"]["status"] = "NoOutages"
        with self.assertRaises(ValidationError):
            self.validate_data(data)

if __name__ == "__main__":
    unittest.main()
